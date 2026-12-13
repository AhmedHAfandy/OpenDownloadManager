# Security policy
- Download engine RPC: 127.0.0.1 only, random per-session secret kept in a private (0600) config file that is deleted on exit; never on the command line.
- Filenames are sanitised (no separators, no `..`, Windows reserved names); existing files are never overwritten (aria2 renames instead).
- Logs never contain URL queries, credentials or cookies. No telemetry.
- Report vulnerabilities privately via GitHub Security Advisories on the project repository.
