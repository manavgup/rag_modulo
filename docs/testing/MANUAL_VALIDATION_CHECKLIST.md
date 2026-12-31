# Manual validation checklist

## Local stack

- [ ] `cp .env.example .env` and set keys
- [ ] `make local-dev-setup`
- [ ] `make local-dev-infra`
- [ ] `make local-dev-all`
- [ ] `make local-dev-status` shows backend, frontend, and infra
- [ ] http://localhost:3000 loads
- [ ] http://localhost:8000/docs loads

## Search

- [ ] Create a collection
- [ ] Upload a document
- [ ] Wait until the collection is ready
- [ ] Ask a question
- [ ] Confirm the answer can include `[S#]` citations

## Stop

- [ ] `make local-dev-stop`
