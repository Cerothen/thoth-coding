# Routing

Tools don’t ask for a provider. They ask for an alias, and Thoth decides who answers.

## Aliases

An alias is a model name such as `thoth-coder` with a list of providers. The first one that answers wins. If it fails or has reached its limit, the next one is tried.

An alias without an order of its own tries the providers by [tier and weight](providers.md#change-a-provider).

### Change an alias

1. Click it.
2. **Served by** says whether the local model may answer too, or only the local model.
3. Under **Order of providers**, link providers and drag them into place. Choose the model for each.
4. **Hard requests go to** names another alias, for when a model gives up or asks for help.

The default alias gets the requests for unknown models, so it can’t be deleted.

## Local model

The coordinator answers first and hands hard work to the providers. It runs on this machine’s graphics card.

- **Change model** downloads another one from the Ollama library and puts it in place.
- **Find the largest context** loads the model with more and more context until the card is full. It takes a few minutes, and the local model can’t answer meanwhile.
