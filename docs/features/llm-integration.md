# LLM integration

## Current providers

Documented providers for current use:

- OpenAI (`OPENAI_API_KEY`)
- Anthropic (`ANTHROPIC_API_KEY`)

WatsonX code may still exist while retirement is in progress ([#919](https://github.com/manavgup/rag_modulo/issues/919)). Do not treat WatsonX as a supported default.

## How a request uses a provider

1. Pipeline resolution picks the user's pipeline and provider
2. `GenerationStage` loads the provider
3. The prompt is assembled with `EVIDENCE` and `QUESTION`
4. The provider generates one answer
5. Inline `[S#]` citations are validated

Factory: `backend/rag_solution/generation/providers/factory.py`

## Configuration

```bash
LLM_PROVIDER=openai
OPENAI_API_KEY=...
# or
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=...
```

See [Configuration](../configuration.md).
