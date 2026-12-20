from waitress import serve
from app import create_app, config


def main():
    app = create_app()
    serve(
        app,
        host="0.0.0.0",
        threads=config.threads,
        port=config.server_port,
    )


if __name__ == "__main__":
    main()
