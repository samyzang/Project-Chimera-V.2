# Local configuration

`interceptors.json` maps each workload id to the inboxes its swarm reads. Copy
`interceptors.example.json` to `interceptors.json` and replace the ids and values.

The file names environment variables, never secrets. Put each token in `.env`
under the name you chose, and keep one set of credentials per engagement so no
engagement's tokens can read another's data. Interceptors only read; they cannot
post, send or edit anything.
