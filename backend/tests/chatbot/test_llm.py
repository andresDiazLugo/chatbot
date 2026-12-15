from app.chatbot.llm import cost_micro_usd


def test_cost_uses_the_model_price_per_million_tokens() -> None:
    # gpt-6-luna: $0.10 input and $0.50 output per million tokens
    assert cost_micro_usd("gpt-6-luna", 1_000_000, 1_000_000) == 600_000
    assert cost_micro_usd("gpt-6-luna", 2_000, 500) == 450


def test_unknown_models_cost_nothing_instead_of_guessing() -> None:
    assert cost_micro_usd("unknown-model", 1_000, 1_000) == 0
