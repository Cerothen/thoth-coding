<!-- Installed by thoth and rewritten on every update; put your own rules in another file. -->
# Language tools on this machine

All of these are installed; use the project's own config and versions first.

| Language | Build and test | Lint and format |
| --- | --- | --- |
| C#, VB, F# | `dotnet build`, `dotnet test`, `dotnet-ef` | `dotnet format` (C#, VB), `csharpier` (C#), `fantomas` (F#) |
| JS / TS | `npm`, `pnpm`, `bun`, `vitest`, `tsc` | `eslint`, `biome`, `prettier` |
| Python | `uv`, `pytest` | `ruff`, `pyright` |
| Go | `go test`, `gotestsum`, `dlv` | `golangci-lint`, `staticcheck`, `gofumpt` |
| Rust | `cargo nextest run` | `cargo clippy`, `cargo fmt` |
| Java / Kotlin | `mvn`, `gradle`, `kotlinc` | `ktlint` (Kotlin) |
| C / C++ | `cmake`, `ninja`, `gdb` | `clang-tidy`, `clang-format`, `cppcheck` |
| PHP | `composer`, `phpunit` | `phpstan`, `php-cs-fixer` |
| Ruby | `bundle`, `rspec` | `rubocop` |
| Lua | `busted` | `luacheck`, `stylua` |
| Shell / PowerShell | `bats`, `pwsh` | `shellcheck`, `shfmt` |
| SQL | | `sqlfluff` |

## Serena
- Call `activate_project` with the repository's path before its symbol tools.
- A new project starts with only its most common language. For a mixed repository add the others to
  `language_servers` in `.serena/project.yml` (`csharp`, `vbnet`, `fsharp`, `typescript`, `python`, `go`, `rust`, `java`,
  `kotlin`, `cpp`, `php`, `ruby`, `lua`, `bash`, `powershell`), then activate it again.
- .NET: run `dotnet restore` first, or symbols from packages (and all F# symbols) are missing.
