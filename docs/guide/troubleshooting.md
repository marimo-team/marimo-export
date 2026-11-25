---
title: "Troubleshooting"
description: "Diagnose missing executable, permissions, state selection, renderer, and recording integrity errors."
---

# Troubleshooting

| Symptom                                                  | Check                                                                                                                                                                    |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The recorder cannot start `marimo`                       | Activate the notebook environment and run `marimo --help`. For a separate Python environment, pass the command argv to [`open_host()`](../reference/python/host-client). |
| The host lacks a required operation                      | Read the operation name in the error. Review the notebook's grant, the [tested host release](../reference/compatibility), and the operations required by the plan.       |
| A named read cannot find a value                         | Run `marimo-export inspect NOTEBOOK --json`. Confirm the variable is bound in the requested state and its JSON Pointer selects the intended part.                        |
| A chart has no accepted representation                   | Check that the notebook environment has the renderer needed for your requested type, then inspect the same value live.                                                   |
| A warm run fails after a matplotlib cell                 | Check the marimo [cell cache policy](../concepts/caching). On 0.26.0 try `--no-cache-cells` and record again.                                                            |
| A control value is rejected                              | Inspect the control domain and supply its frontend representation. If another client changes the control, resolve the conflict and start a new recording.                |
| A recording destination exists                           | Use a new directory or pass `--replace` to replace the complete destination after verification.                                                                          |
| A reader cannot find the requested state                 | Check the aliases and supply the complete vector using exactly the manifest's input names.                                                                               |
| Verification reports a digest mismatch or a missing file | Compare the deployed directory with its source and publish the state documents and media belonging to this manifest.                                                     |
| A state or media file exceeds a byte budget              | Choose fewer cell outputs or raise the [reader limits](../reference/recording) to fit the material you intend to serve.                                                  |
| Opening static files fails in the browser                | Use an HTTP server on localhost for development, or HTTPS in production. Check the deployment prefix and cross-origin permissions.                                       |
