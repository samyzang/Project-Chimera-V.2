# Local configuration

`interceptors.json` maps each workload id to the inboxes its swarm reads. Copy
`interceptors.example.json` to `interceptors.json` and replace the ids and values.

The file names environment variables, never secrets. Put each token in `.env`
under the name you chose, and keep one set of credentials per engagement so no
engagement's tokens can read another's data. Interceptors only read; they cannot
post, send or edit anything.

`tool_runners.json` configures the read-only swarm tools per workload. Copy
`tool_runners.example.json` to `tool_runners.json`:

- `test_command` is the argv `test_runner` runs in the workspace container (no
  shell). An agent can only add one test path or selector inside the workspace;
  it can never change the command. Without it, `test_runner` refuses.
- `jira_projects` are the only Jira projects `jira_read` may read, using the
  engagement's own Jira credentials from `interceptors.json`. Without it,
  `jira_read` refuses.
