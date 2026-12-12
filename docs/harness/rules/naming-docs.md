---
domain: naming-docs
rules: [26]
paths:
  - "components/nginx-module/src/**"
  - "components/rust-converter/src/**"
  - "tools/**"
---

## Naming & Documentation Discipline

### 26. Naming and documentation discipline

Required:
- Use meaningful, descriptive names for all functions, variables, types, and
  constants.  Avoid single-letter names outside of short loop counters (`i`,
  `j`, `n`) and well-established NGINX conventions (`r`, `cf`, `ctx`, `cl`).
  When a name encodes a unit or semantic (for example `elapsed_ms`,
  `pattern_count`), the name must match what the value actually represents.
- NGINX logging macros (`ngx_log_error` and `ngx_log_debug0` through
  `ngx_log_debug8`) follow framework conventions. Do not rename them. For
  `ngx_log_debug0` through `ngx_log_debug8`, the trailing digit indicates the
  argument count, not a version or sequence.
- Document public functions, including parameters, return values, side effects
  and safety requirements. For internal helpers, document non-obvious contracts,
  ownership, failure modes or side effects. Omit comments that only restate
  the signature.
  Use `/* */` in C, docstrings in Python and `#` blocks in shell.
  Use `///` for Rust API documentation and `//` for internal notes.
- Complex or non-obvious logic must have inline comments explaining the
  reasoning. Not restating what the code does, but why it does it and what
  invariants it relies on.
- When a test reimplements production logic (because the production function
  cannot link), the test must document the divergence risk and the
  semantic contract it mirrors.
- Struct and enum type definitions must have a comment describing the purpose
  of the type and the meaning of each field/variant, especially for types
  that cross language or module boundaries (FFI structs, shared config types).
- Shell scripts must document each function with a comment block stating
  purpose, arguments, output, and exit behavior. The script must extract
  repeated string constants into `readonly` variables with descriptive names.
