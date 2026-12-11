# Security Policy

---

## Supported Versions
Security fixes are provided for the latest `0.x` minor release of `pytest-astgraph` on Python 3.11 through 3.14.

---

## Reporting a Vulnerability
Please do not open a public GitHub issue for suspected security vulnerabilities. Instead, use GitHub's private Security Advisories flow (`Security -> Advisories -> Report a vulnerability` on `https://github.com/alirezatheh/pytest-astgraph/security/advisories/new`) or email `alirezatheh@gmail.com` with `[SECURITY] pytest-astgraph` in the subject line.

Please include a minimal reproduction snippet, affected package and Python versions, and potential impact. Relevant areas of scope include: AST parsing of untrusted Python source files, git subprocess argument handling, CLI path traversal, and MCP JSON-RPC stdio message handling.

You will receive an acknowledgment within 72 hours and a coordinated fix and release timeline once reproduced.
