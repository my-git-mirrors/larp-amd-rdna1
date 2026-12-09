"""AppImage entry point for a separately frozen umu-launcher."""
import os

from system_certificates import configure_system_certificates

configure_system_certificates()

from umu.__main__ import main


def restore_host_environment() -> None:
    # PyInstaller changes this path for its own libraries. Wine and the Steam
    # runtime must instead inherit the environment that existed before umu.
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is None:
        os.environ.pop("LD_LIBRARY_PATH", None)
    else:
        os.environ["LD_LIBRARY_PATH"] = original
    os.environ.pop("PYINSTALLER_RESET_ENVIRONMENT", None)


if __name__ == "__main__":
    restore_host_environment()
    raise SystemExit(main())
