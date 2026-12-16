"""Voice-mode prompt guidance for natural conversational disfluencies."""

from companion.voice.services.conversational_style import (
    VOICE_CONVERSATIONAL_STYLE_INSTRUCTION,
    build_conversation_system_prompt,
)


def test_voice_mode_adds_contextual_disfluency_guidance() -> None:
    prompt = build_conversation_system_prompt("Ты — Айри.", response_mode="voice")

    assert prompt.startswith("Ты — Айри.")
    assert "разговорные заминки" in prompt
    assert "НЕПОСРЕДСТВЕННО ВНУТРИ" in prompt
    assert "Нуу... я бы здесь" in prompt
    assert "не стремись специально их добавлять" in prompt


def test_text_mode_does_not_add_voice_disfluency_guidance() -> None:
    prompt = build_conversation_system_prompt("Ты — Айри.", response_mode="text")
    assert prompt == "Ты — Айри."


def test_voice_disfluencies_can_be_disabled() -> None:
    prompt = build_conversation_system_prompt(
        "Ты — Айри.", response_mode="voice", enabled=False
    )
    assert prompt == "Ты — Айри."


def test_style_instruction_does_not_request_standalone_waiting_phrases() -> None:
    prompt = VOICE_CONVERSATIONAL_STYLE_INSTRUCTION
    assert "только ради заполнения ожидания" in prompt
    assert "внутри" in prompt.lower()
