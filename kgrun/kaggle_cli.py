"""The official Kaggle CLI, optionally with its token self-check skipped.

    python -m kgrun.kaggle_cli kernels list --mine

Kaggle CLI 2.x checks an access token by sending it in a request *body* before any call.
When the token is injected into request *headers* by a network proxy (e.g. a sandbox's
credential proxy), the CLI only holds a placeholder, that check fails, and every command
says "Authentication required". With ``KGRUN_TOKEN_VIA_PROXY=1`` the check is replaced by
the user name from ``KAGGLE_USERNAME``; all real API calls still carry the proxy's token.
Without that variable this module is exactly ``kaggle``.
"""
import os
import sys


def main(argv=None):
    if os.environ.get("KGRUN_TOKEN_VIA_PROXY") == "1":
        user = os.environ.get("KAGGLE_USERNAME")
        if not user:
            sys.exit("KGRUN_TOKEN_VIA_PROXY=1 needs KAGGLE_USERNAME")
        os.environ.setdefault("KAGGLE_API_TOKEN", "proxy-injected")
        from kaggle.api.kaggle_api_extended import KaggleApi

        KaggleApi._introspect_token = lambda self, token: user
    from kaggle.cli import main as kaggle_main

    if argv is not None:
        sys.argv = ["kaggle", *argv]
    return kaggle_main()


if __name__ == "__main__":
    sys.exit(main())
