# Development workflow

Use the containerless local targets.

```bash
make local-dev-infra
make local-dev-backend    # terminal 1
make local-dev-frontend   # terminal 2
```

Or:

```bash
make local-dev-all
```

Frontend: Create React App on port 3000.  
Backend: Uvicorn reload on port 8000.

Stop with `make local-dev-stop`.
