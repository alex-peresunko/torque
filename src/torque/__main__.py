"""Entry point: ``uv run torque`` or ``python -m torque``."""

from torque.app import App


def main() -> None:
    App().run()


if __name__ == "__main__":
    main()
