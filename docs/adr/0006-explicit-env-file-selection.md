# Explicit `ENV_FILE` selection that fails fast

`resolve_env_file()` (`hakkagpt/config.py`) chooses the env file when settings are built, not at import time:

- A non-blank `ENV_FILE` is used as given, with relative paths resolved against the working directory. If that file is missing, it raises `RuntimeError` instead of silently falling back to `.env`.
- Otherwise it uses `find_dotenv(usecwd=True)`.
- OS environment variables still override the file.

We chose one explicit file over profiles or several layered files, so it is always obvious which secrets a process loaded. The token CLI (`hakkagpt/cli.py`) reads only `FASTAPI_AUTH_KEY`, so an unrelated invalid setting cannot stop it from issuing tokens.
