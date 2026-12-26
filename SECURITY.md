# Security and responsible reporting

## Report a problem privately

Use **Security → Report a vulnerability** on the repository if private reporting is enabled. Otherwise contact the repository owner through a private channel you already share. Keep credentials, real inputs and sensitive reproduction details out of issues and pull requests.

Include the affected commit, launch mode, expected access boundary and a minimal example using synthetic data. If a credential was exposed, revoke it with its provider.

## Deployment boundaries

- Keep the launchers bound to loopback. Studio accounts are local and registration is open on the host. Provider keys and quotas are shared across accounts on that installation.
- Protect the database and backups. Input snapshots, results and saved preferences can contain plaintext data.
- Use a separate test database. Do not commit databases, browser cookies, tokens, keys, personal documents or model logs.
- Review the destinations listed in each external task. Only register read-only services you control. Treat generated code as untrusted.
- The older dashboards have independent access controls. Studio login does not protect their routes.

See [Studio settings](docs/STUDIO.md#limits-and-privacy) for storage, execution and provider limits.

The [system security audit](docs/SECURITY_AUDIT.md) lists current mitigations, unresolved risks, and release gates.
