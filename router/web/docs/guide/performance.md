# Performance

How fast the models answer, and what slows the local one down. The same report is in the terminal: `thoth perf`.

## What takes the time

Each local call has four parts:

- **Waiting in line:** another call was still running. Ollama answers one at a time.
- **Loading the model:** it wasn’t in GPU memory, or an app asked for other settings.
- **Reading prompts:** the longer the prompt, the longer this takes. Parts that are still in the cache aren’t read again.
- **Writing replies:** hidden thinking counts too.

Below are the likely causes, the costliest first, each with what helps. The settings of the local model are under [Routing](routing.md#local-model).

## Speed per model

Medians for each provider and model. *First word* is the time until text or a tool call arrived. A provider that hides its thinking looks faster than it is.

## Speed per setting

The local model with each mix of context size, KV cache, CPU threads and layers on the GPU that it ran with. If fewer than all layers are on the GPU, the CPU does the rest, and that is slow.

## Local calls

Every call that Ollama answered, including those of apps that don’t go through the router, such as Home Assistant. Those that came through the router have **Details**, with the text and the load of the machine.

Local calls are known as far back as the system’s log reaches.
