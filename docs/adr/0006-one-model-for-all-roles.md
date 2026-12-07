# One model for all roles

Implementer and reviewer both run on `opencode-go/deepseek-v4.1-flash`. The model lives
in config and can be overridden per repo.

## Considered option

Separate vendors for implementation and review, so the reviewer does not share the
implementer's blind spots. That is the better default for quality but spends Anthropic
credit. The user deliberately wants everything on the Go subscription. If review quality
falls short, switching is one line of config.
