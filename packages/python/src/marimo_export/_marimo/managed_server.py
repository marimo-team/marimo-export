"""Run the managed marimo server adapter."""

from marimo_export._marimo.compat.managed_server import main, owned_host_token

__all__ = ["owned_host_token"]

if __name__ == "__main__":
    main()
