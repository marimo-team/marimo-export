--------------------------- MODULE ExportOperation ---------------------------
(***************************************************************************)
(* One `ExportOperation.run(record(...))` on a borrowed host that moves one *)
(* control away from its baseline and restores it.                         *)
(*                                                                         *)
(* `step` is the export task inside `settled()`. `Finish` is the caller's  *)
(* `ExportOperation.run` finally block. `settled()` answers a native       *)
(* `Task.cancel()` by cancelling the export's AnyIO scope and waiting, so  *)
(* both cancellation kinds reach the export at its unshielded awaits:      *)
(* before the control write is sent, during capture, and during verify.   *)
(* The write's confirmation and restoration run shielded.                  *)
(*                                                                         *)
(* Each control write is modeled as two atomic steps: Read (observe the    *)
(* current binding value and revision) followed by Send (submit the commit *)
(* carrying that revision).                                                *)
(*                                                                         *)
(* - `CasMode = "atomic"` (a host input driver with server-side revision   *)
(*   compare-and-set): the host verifies `seenRev = rev` and rejects stale *)
(*   commits with a conflict without overwriting. Even with                *)
(*   `AllowToctou = TRUE`, `AuthorEditSurvives` holds everywhere during    *)
(*   both move and restore.                                                *)
(* - `CasMode = "guarded"` (a client-guarded input driver on a host that   *)
(*   applies writes unconditionally): the client checks before sending.    *)
(*   With `AllowToctou = FALSE`, the single-step guarded contract holds;   *)
(*   with `AllowToctou = TRUE`, an edit between Read and Send violates     *)
(*   `AuthorEditSurvives`, proving atomic CAS closes that exact race.      *)
(*                                                                         *)
(* `reads` is whether the bound value reader's `check` accepts every read  *)
(* and the session rules of the plan (`"served"`), or refuses them         *)
(* (`"unsupported"`), such as a transform in a language it does not run or *)
(* a source that does not compile. With `Preflight = TRUE`, the export     *)
(* calls `check` after binding drivers and before `drive_states`. With     *)
(* `Preflight = FALSE`, the read fails at capture, after the move write,   *)
(* and `NoInputWriteForUnsupportedReads` breaks.                           *)
(***************************************************************************)
EXTENDS Naturals, TLC

CONSTANTS
    CancelKinds,
    CasMode,
    AllowToctou,
    Preflight

ASSUME
    /\ CasMode \in {"atomic", "guarded"}
    /\ AllowToctou \in BOOLEAN
    /\ Preflight \in BOOLEAN

VARIABLES
    reads,        \* "served" or "unsupported" by the bound value reader
    wrote,        \* the export sent a control write
    step,         \* the export task's await, or how it ended
    cancel,       \* "none" until the caller or `ExportOperation.cancel()` asks once
    inputs,       \* the control's value on the borrowed host
    rev,          \* the host's binding revision, incremented on every host write
    seenRev,      \* revision observed by Read for the pending Send, or NoRev (0)
    held,         \* the state driver's record of that control
    edited,       \* another client wrote the control
    casConflict,  \* "none", or the phase ("move" / "restore") rejected by CAS
    hostFailed,   \* a host request failed
    error,        \* the error the export task raises
    dest,         \* the destination directory
    outcome, restoration, publication  \* the operation snapshot

vars == <<reads, wrote, step, cancel, inputs, rev, seenRev, held, edited, casConflict,
          hostFailed, error, dest, outcome, restoration, publication>>

NoRev == 0
Revisions == 1..4
Terminal == outcome # "running"
Cancelled == cancel # "none"
InWriteWindow == step \in {"move_send", "restore_send"}

TypeOK ==
    /\ reads \in {"served", "unsupported"}
    /\ wrote \in BOOLEAN
    /\ step \in {"preflight", "move_read", "move_send", "confirm", "capture",
                 "restore_read", "restore_send", "verify", "publish",
                 "returned", "raised"}
    /\ cancel \in {"none"} \cup CancelKinds
    /\ inputs \in {"baseline", "moved", "author"}
    /\ rev \in Revisions
    /\ seenRev \in {NoRev} \cup Revisions
    /\ held \in {"baseline", "unconfirmed", "written"}
    /\ edited \in BOOLEAN
    /\ casConflict \in {"none", "move", "restore"}
    /\ hostFailed \in BOOLEAN
    /\ error \in {"none", "cancelled", "host", "conflict", "unsupported"}
    /\ dest \in {"prior", "new"}
    /\ outcome \in {"running", "succeeded", "failed", "cancelled"}
    /\ restoration \in {"pending", "not_needed", "restored", "conflict", "failed"}
    /\ publication \in {"pending", "committed", "unchanged"}

Init ==
    /\ reads \in {"served", "unsupported"}
    /\ wrote = FALSE
    /\ step = "preflight"
    /\ cancel = "none"
    /\ inputs = "baseline"
    /\ rev = 1
    /\ seenRev = NoRev
    /\ held = "baseline"
    /\ edited = FALSE
    /\ casConflict = "none"
    /\ hostFailed = FALSE
    /\ error = "none"
    /\ dest = "prior"
    /\ outcome = "running"
    /\ restoration = "pending"
    /\ publication = "pending"

\* A failure inside `drive_states` leaves through restoration.
Fail(kind) == step' = "restore_read" /\ error' = kind /\ seenRev' = NoRev

\* The first error stays primary. Restoration's own failure raises only without one.
FinishRestore(res) ==
    LET failure == CASE res = "conflict" -> "conflict"
                     [] res = "failed" -> "host"
                     [] OTHER -> "none"
        raised == IF error = "none" THEN failure ELSE error
    IN /\ restoration' = res
       /\ error' = raised
       /\ step' = IF raised = "none" THEN "verify" ELSE "raised"
       /\ seenRev' = NoRev

-----------------------------------------------------------------------------
(* Environment *)

Cancel(kind) ==
    /\ ~Terminal /\ ~Cancelled
    /\ cancel' = kind
    /\ UNCHANGED <<reads, wrote, step, inputs, rev, seenRev, held, edited, casConflict,
                   hostFailed, error, dest, outcome, restoration, publication>>

AuthorEdit ==
    /\ ~Terminal /\ ~edited
    /\ (AllowToctou \/ ~InWriteWindow)
    /\ inputs' = "author" /\ rev' = rev + 1 /\ edited' = TRUE
    /\ UNCHANGED <<reads, wrote, step, cancel, seenRev, held, casConflict, hostFailed,
                   error, dest, outcome, restoration, publication>>

-----------------------------------------------------------------------------
(* Export task *)

\* After binding drivers, pass every read and the session rules to the bound
\* value reader's `check`, which returns or raises without awaiting, so a
\* cancellation reaches the export at its next step.
CheckReads ==
    /\ step = "preflight"
    /\ IF Preflight /\ reads = "unsupported"
         THEN step' = "raised" /\ error' = "unsupported"
         ELSE step' = "move_read" /\ UNCHANGED error
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, seenRev, held, edited, casConflict,
                   hostFailed, dest, outcome, restoration, publication>>

\* Observe the control value and revision before submitting a move write.
\* Stops on cancellation and refuses a control another client already changed.
MoveRead ==
    /\ step = "move_read"
    /\ IF Cancelled
         THEN Fail("cancelled")
         ELSE IF inputs = "author"
           THEN Fail("conflict")
           ELSE step' = "move_send" /\ seenRev' = rev /\ UNCHANGED error
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, held, edited, casConflict, hostFailed,
                   dest, outcome, restoration, publication>>

\* Submit the move write carrying `seenRev`. Still unshielded before sending.
\* Under `"atomic"`, a stale revision is rejected with a conflict without
\* modifying `inputs`. Under `"guarded"`, the host applies it unconditionally.
MoveSend ==
    /\ step = "move_send"
    /\ IF Cancelled
         THEN Fail("cancelled") /\ UNCHANGED <<wrote, inputs, rev, held, casConflict>>
         ELSE IF CasMode = "atomic" /\ seenRev # rev
           THEN Fail("conflict") /\ casConflict' = "move"
                /\ UNCHANGED <<wrote, inputs, rev, held>>
           ELSE /\ step' = "confirm"
                /\ wrote' = TRUE
                /\ inputs' = "moved"
                /\ rev' = rev + 1
                /\ seenRev' = NoRev
                /\ held' = "unconfirmed"
                /\ UNCHANGED <<error, casConflict>>
    /\ UNCHANGED <<reads, cancel, edited, hostFailed, dest, outcome, restoration, publication>>

\* Shielded from the first send: the write confirms, or its record stays unconfirmed.
Confirm ==
    /\ step = "confirm"
    /\ \/ /\ inputs = "moved"
          /\ step' = "capture" /\ held' = "written"
          /\ UNCHANGED <<seenRev, error, hostFailed>>
       \/ /\ inputs = "author"
          /\ Fail("conflict") /\ UNCHANGED <<held, hostFailed>>
       \/ /\ Fail("host") /\ hostFailed' = TRUE /\ UNCHANGED held
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, edited, casConflict, dest,
                   outcome, restoration, publication>>

\* A read the bound value reader does not serve fails here, after the move.
Capture ==
    /\ step = "capture"
    /\ \/ Cancelled /\ Fail("cancelled") /\ UNCHANGED hostFailed
       \/ Fail("host") /\ hostFailed' = TRUE
       \/ ~Cancelled /\ reads = "unsupported" /\ Fail("unsupported") /\ UNCHANGED hostFailed
       \/ /\ ~Cancelled /\ reads = "served"
          /\ step' = "restore_read" /\ UNCHANGED <<seenRev, error, hostFailed>>
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, held, edited, casConflict, dest,
                   outcome, restoration, publication>>

\* `drive_states` exit, shielded. Read observes the control before deciding
\* whether a restoring write is needed and safe to send.
RestoreRead ==
    /\ step = "restore_read"
    /\ \/ /\ held = "baseline"
          /\ FinishRestore("not_needed") /\ UNCHANGED hostFailed
       \/ /\ held = "unconfirmed"
          /\ FinishRestore("conflict") /\ UNCHANGED hostFailed
       \/ /\ held = "written" /\ inputs = "author"
          /\ FinishRestore("conflict") /\ UNCHANGED hostFailed
       \/ /\ held = "written" /\ inputs = "moved"
          /\ step' = "restore_send" /\ seenRev' = rev
          /\ UNCHANGED <<error, restoration, hostFailed>>
       \/ /\ held = "written"
          /\ FinishRestore("failed") /\ hostFailed' = TRUE
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, held, edited, casConflict, dest,
                   outcome, publication>>

\* Shielded restoring write carrying `seenRev`. Under `"atomic"`, a stale
\* revision returns a conflict and leaves the author's edit intact.
RestoreSend ==
    /\ step = "restore_send"
    /\ \/ /\ CasMode = "atomic" /\ seenRev # rev
          /\ FinishRestore("conflict") /\ casConflict' = "restore"
          /\ UNCHANGED <<inputs, rev, hostFailed>>
       \/ /\ (CasMode = "guarded" \/ seenRev = rev)
          /\ inputs' = "baseline" /\ rev' = rev + 1
          /\ FinishRestore("restored")
          /\ UNCHANGED <<hostFailed, casConflict>>
       \/ /\ FinishRestore("failed") /\ hostFailed' = TRUE
          /\ UNCHANGED <<inputs, rev, casConflict>>
    /\ UNCHANGED <<reads, wrote, cancel, held, edited, dest, outcome, publication>>

Verify ==
    /\ step = "verify"
    /\ IF Cancelled
         THEN step' = "raised" /\ error' = "cancelled"
         ELSE step' = "publish" /\ UNCHANGED error
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, seenRev, held, edited, casConflict,
                   hostFailed, dest, outcome, restoration, publication>>

\* `delivery.commit()` and `published()` run without an await between them.
Publish ==
    /\ step = "publish"
    /\ step' = "returned" /\ dest' = "new" /\ publication' = "committed"
    /\ UNCHANGED <<reads, wrote, cancel, inputs, rev, seenRev, held, edited, casConflict,
                   hostFailed, error, outcome, restoration>>

-----------------------------------------------------------------------------
(* Caller *)

\* `settled()` returns once the export task ended. A native cancellation
\* raises after a returned export, an AnyIO cancellation keeps its result.
Finish ==
    /\ ~Terminal
    /\ step \in {"returned", "raised"}
    /\ outcome' = CASE step = "returned" /\ cancel = "native" -> "cancelled"
                    [] step = "returned" -> "succeeded"
                    [] error = "cancelled" -> "cancelled"
                    [] OTHER -> "failed"
    /\ publication' = IF publication = "pending" THEN "unchanged" ELSE publication
    /\ restoration' = IF restoration = "pending" THEN "not_needed" ELSE restoration
    /\ UNCHANGED <<reads, wrote, step, cancel, inputs, rev, seenRev, held, edited, casConflict,
                   hostFailed, error, dest>>

Done == Terminal /\ UNCHANGED vars

Next ==
    \/ \E kind \in CancelKinds : Cancel(kind)
    \/ AuthorEdit
    \/ CheckReads \/ MoveRead \/ MoveSend \/ Confirm \/ Capture
    \/ RestoreRead \/ RestoreSend \/ Verify \/ Publish
    \/ Finish
    \/ Done

Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
(* Contracts *)

\* Writes and restoration never overwrite another client's value.
AuthorEditSurvives == edited => inputs = "author"

\* Cancellation alone never leaves a borrowed control moved.
CancelRestoresInputs ==
    Terminal /\ ~hostFailed /\ ~edited => inputs = "baseline"

\* A control left moved is named by the restoration result.
MovedInputsReported ==
    Terminal /\ inputs = "moved" => restoration \in {"conflict", "failed"}

\* The terminal snapshot follows restoration and the export task's end.
TerminalAfterCleanup == Terminal => step \in {"returned", "raised"}

\* `publication` reports the destination whatever the outcome.
PublicationReportsDestination ==
    Terminal => ((publication = "committed") <=> (dest = "new"))

SucceededIsPublished == outcome = "succeeded" => dest = "new"

CancelledWasRequested == outcome = "cancelled" => Cancelled

\* A plan the bound value reader cannot serve never changes an input.
NoInputWriteForUnsupportedReads == reads = "unsupported" => ~wrote

=============================================================================
