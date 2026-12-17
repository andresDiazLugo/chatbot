# Conversation engine

## Conversation engine and LangGraph

LangGraph is the orchestration mechanism for complex conversational flows. It is not the database, the business logic, the permission system, or sole execution engine.

### High-level message flow

```text
Incoming message
      |
      v
Normalize / validate channel input
      |
      v
Load user, workspace, contact and conversation context
      |
      v
Deterministic router
      |
      +---- Simple greeting / farewell / command
      |
      +---- Existing human handoff state
      |
      +---- Known deterministic operation
      |
      +---- Complex or ambiguous intent
                    |
                    v
              LangGraph flow
                    |
             Intent / tool planning
                    |
             Permission validation
                    |
             Tool execution
                    |
             Result interpretation
                    |
             Response generation
                    |
                    v
              Persist and deliver
```

The exact graph will evolve. Keep the routing policy explicit and testable.

### Deterministic routing

Do not send every incoming message to an LLM.

Handle simple cases without model calls when safe and appropriate:

- Greetings and farewells.
- Explicit commands.
- Known conversation states.
- Human handoff state.
- Simple navigation or help commands.
- Other predictable, low-risk interactions.

Do not rely solely on elapsed time to decide whether a conversation is new or ongoing. Use conversation state, active task/context, recent messages, and intent.

### Layered instructions

Build prompts from separate, versionable layers:

1. **Platform instructions:** product identity, platform scope, global policies, and safety constraints.
2. **Workspace/tenant instructions:** workspace identity, tone, preferences, and workspace-specific policies.
3. **Assistant instructions:** assistant purpose and behavior.
4. **Micro-app instructions:** domain-specific guidance for scheduling, finance, etc.

The assistant's own layer (3) is built from fixed sections that the platform defines: `role`, `tone`, `business` and `rules`, always in that order and under fixed titles, followed by the optional free-form `instructions` of the configuration. The tenant writes only the text of each section; a section that contains a title of its own cannot move or hide another one. A chatbot that uses no section sends its `instructions` unchanged. Like every prompt, this is not a security boundary: tools, identity levels and channels are enforced in code.
5. **Runtime context:** authenticated user, workspace, channel, contact, conversation state, and permitted capabilities.

Do not merge all configuration into one unstructured prompt string. Keep provenance and versions for each layer.

### Security boundary

Prompts are not an authorization or security boundary.

The backend must independently enforce:

- Workspace membership.
- Permission checks.
- Tool allowlists.
- Input schema validation.
- Resource ownership.
- Confirmation for sensitive or irreversible operations.
- Rate limits and usage limits.
- Output filtering where required.

Treat user messages, tool results, retrieved documents, and external API responses as untrusted data. Do not allow them to override system policies.

Do not expose private chain-of-thought. It is acceptable to expose structured decisions, selected routes, tool calls, sanitized results, and concise explanations.

### Model/provider abstraction

Avoid coupling domain services directly to one LLM provider SDK. Define a small adapter boundary for model calls, structured outputs, streaming, usage, and provider errors.

Do not build an elaborate generic AI framework before there are multiple real providers or model-specific needs.


## Voice and additional channels

Voice is a future channel, not a requirement for the first release.

Prepare the architecture so voice can reuse:

- The same conversation engine.
- The same contact and conversation model.
- The same tool registry and execution runtime.
- The same authorization and channel policies.
- The same observability event model.

A possible initial voice pipeline:

```text
Audio input
   -> Speech-to-text
   -> Shared Conversation Engine
   -> Tool / business operations
   -> Response text
   -> Text-to-speech
   -> Audio output
```

Do not use LangGraph as the audio transport or real-time media engine. Real-time audio transport and conversational orchestration are separate concerns.

Tools should declare whether they are available to text, voice, UI, or automation callers.

