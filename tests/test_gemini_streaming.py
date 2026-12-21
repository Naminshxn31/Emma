"""Speech boundaries and slow tools must not hold up the live audio stream."""
import asyncio
from types import SimpleNamespace as N

from app import tools
from app.providers.gemini import GeminiProvider
from app.vad_gate import VadGate


class LiveSession:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.responses = []
        self.input = []

    async def receive(self):
        while True:
            message = await self.incoming.get()
            if message is None:
                return
            yield message
            if getattr(getattr(message, "server_content", None), "turn_complete", False):
                return

    async def send_realtime_input(self, **payload):
        self.input.append(payload)

    async def send_tool_response(self, **payload):
        self.responses.append(payload)


def content(**fields):
    return N(server_content=N(**fields))


def call(name):
    return N(tool_call=N(function_calls=[N(id=name, name=name, args={})]))


async def take_until(stream, kind):
    events = []
    async with asyncio.timeout(2):
        async for event in stream:
            events.append(event)
            if event.kind == kind:
                return events
    raise AssertionError(f"stream ended before {kind}")


def test_slow_tools_do_not_hide_audio_or_content_in_the_same_message(monkeypatch):
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        started, release = asyncio.Event(), asyncio.Event()

        async def dispatch(calls):
            started.set()
            await release.wait()
            return [(cid, name, {"ok": True}) for cid, name, _ in calls]

        monkeypatch.setattr(tools, "dispatch_all", dispatch)
        message = call("slow_lookup")
        message.session_resumption_update = N(new_handle="test-handle")
        message.server_content = N(
            output_transcription=N(text="Still speaking."),
            model_turn=N(parts=[N(inline_data=N(data=b"\x01\x02"))]),
            turn_complete=True,
        )
        session.incoming.put_nowait(message)
        stream = provider.events()
        try:
            events = await take_until(stream, "turn_complete")
            assert any(e.audio == b"\x01\x02" for e in events)
            assert any(e.text == "Still speaking." for e in events)
            assert provider._resume_handle == "test-handle"
            assert not session.responses
            await asyncio.wait_for(started.wait(), 2)
            # Interruption and incoming text must also pass the waiting tool.
            session.incoming.put_nowait(content(
                interrupted=True, input_transcription=N(text="A question.")))
            events = await take_until(stream, "user_transcript")
            assert "interrupted" in [e.kind for e in events]
            release.set()
            await take_until(stream, "tool_result")
            assert session.responses[0]["function_responses"][0].id == "slow_lookup"
        finally:
            await stream.aclose()
        assert provider._event_tasks == []
    asyncio.run(scenario())


def test_tool_batches_keep_order_while_audio_continues(monkeypatch):
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        release = asyncio.Event()
        order = []

        async def dispatch(calls):
            name = calls[0][1]
            order.append(name)
            if name == "first":
                await release.wait()
            return [(cid, name, {"ok": True}) for cid, name, _ in calls]

        monkeypatch.setattr(tools, "dispatch_all", dispatch)
        for name in ("first", "second"):
            session.incoming.put_nowait(call(name))
        session.incoming.put_nowait(content(model_turn=N(parts=[N(inline_data=N(data=b"audio"))])))
        stream = provider.events()
        try:
            await take_until(stream, "audio")
            assert "second" not in order
            release.set()
            await take_until(stream, "tool_result")
            await take_until(stream, "tool_result")
            assert order == ["first", "second"]
            assert [r["function_responses"][0].id for r in session.responses] == order
        finally:
            await stream.aclose()
    asyncio.run(scenario())


def test_closing_stream_cancels_waiting_work_and_discards_queued_tools(monkeypatch):
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        started, cancelled = asyncio.Event(), asyncio.Event()
        calls_seen = []

        async def dispatch(calls):
            calls_seen.extend(name for _, name, _ in calls)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        monkeypatch.setattr(tools, "dispatch_all", dispatch)
        session.incoming.put_nowait(call("first"))
        session.incoming.put_nowait(call("must_not_run"))
        stream = provider.events()
        await take_until(stream, "tool_call")
        await asyncio.wait_for(started.wait(), 2)
        tasks = list(provider._event_tasks)
        await stream.aclose()
        assert cancelled.is_set()
        assert calls_seen == ["first"]
        assert all(task.done() for task in tasks)
        assert provider._tool_batches.empty()
        assert not session.responses
    asyncio.run(scenario())


def test_tool_failure_is_reported_and_stops_background_tasks(monkeypatch):
    async def dispatch(_):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(tools, "dispatch_all", dispatch)

    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        session.incoming.put_nowait(call("failure"))
        async with asyncio.timeout(2):
            events = [e async for e in provider.events()]
        assert events[-1].kind == "error"
        assert provider._event_tasks == []
    asyncio.run(scenario())


def test_retired_connections_do_not_send_tool_results_to_new_session(monkeypatch):
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = old = LiveSession()
        replacement = LiveSession()

        async def dispatch(calls):
            provider._session = replacement
            return [(cid, name, {"ok": True}) for cid, name, _ in calls]

        monkeypatch.setattr(tools, "dispatch_all", dispatch)
        events = [e async for e in provider._run_tool_calls(call("lookup").tool_call.function_calls)]
        # Audit 27 Oct (C1): the page still gets what the tool did -- it used
        # to get nothing, and the resumed model was never asked again -- but
        # the result enters neither socket.
        assert [e.kind for e in events] == ["tool_call", "tool_result"]
        assert not old.responses and not replacement.responses
    asyncio.run(scenario())


def test_local_vad_emits_one_start_per_accepted_segment_without_relaxing_floor():
    class Detector:
        def __init__(self):
            self.speaking = iter([False, True, True, True, False, True])

        def accept_waveform(self, _):
            pass

        def is_speech_detected(self):
            return next(self.speaking)

    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        provider._vad_gate = VadGate(Detector(), prefix_padding_ms=300,
                                     min_rms=0.04, floor_grace_s=0)
        quiet = b"\x10\x00" * 160
        loud = b"\x00\x10" * 160
        # Below-floor speech is still rejected. An accepted phrase can trail
        # off quietly; only the next accepted phrase opens a new boundary.
        for pcm in (quiet, quiet, loud, quiet, quiet, loud):
            await provider.send_audio(pcm)
        stream = provider.events()
        try:
            assert (await take_until(stream, "speech_started"))[-1].kind == "speech_started"
            assert (await take_until(stream, "speech_started"))[-1].kind == "speech_started"
            assert provider._event_queue.empty()
            assert sum("activity_start" in p for p in session.input) == 2
            assert sum("activity_end" in p for p in session.input) == 1
        finally:
            await stream.aclose()
    asyncio.run(scenario())


def test_input_ids_follow_transcription_boundaries_and_keep_interleaved_chunks():
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        for message in (
            content(input_transcription=N(text="First ")),
            content(output_transcription=N(text="Reply before the last input chunk.")),
            content(input_transcription=N(text="question.")),
            content(turn_complete=True),
            content(input_transcription=N(text="Second question.", finished=True)),
            content(input_transcription=N(text="Third ")),
            content(interrupted=True, input_transcription=N(text="question.", finished=True)),
            content(turn_complete=True),
        ):
            session.incoming.put_nowait(message)
        stream = provider.events()
        try:
            events = await take_until(stream, "turn_complete")
            events += await take_until(stream, "turn_complete")
        finally:
            await stream.aclose()
        rows = {}
        for e in events:
            if e.kind == "user_transcript":
                key = e.data["utterance_id"]
                rows[key] = rows.get(key, "") + e.text
        assert list(rows.values()) == ["First question.", "Second question.", "Third question."]
    asyncio.run(scenario())


def test_unfinished_input_keeps_its_id_when_output_finishes_first():
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        for message in (
            content(input_transcription=N(text="One ", finished=False)),
            content(turn_complete=True),
            content(input_transcription=N(text="question.", finished=True)),
            content(input_transcription=N(text="Another question.", finished=True)),
            content(turn_complete=True),
        ):
            session.incoming.put_nowait(message)
        stream = provider.events()
        try:
            events = await take_until(stream, "turn_complete")
            events += await take_until(stream, "turn_complete")
        finally:
            await stream.aclose()
        inputs = [e for e in events if e.kind == "user_transcript"]
        assert inputs[0].data == inputs[1].data
        assert inputs[1].data != inputs[2].data
    asyncio.run(scenario())


def test_cancelled_queued_tools_never_execute_and_running_result_is_not_sent(monkeypatch):
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        started, release = asyncio.Event(), asyncio.Event()
        executed = []

        async def dispatch(calls):
            executed.extend(name for _, name, _ in calls)
            if calls[0][1] == "running":
                started.set()
                await release.wait()
            return [(cid, name, {"ok": True}) for cid, name, _ in calls]

        monkeypatch.setattr(tools, "dispatch_all", dispatch)
        batch = call("running")
        batch.tool_call.function_calls.extend(call("queued").tool_call.function_calls)
        session.incoming.put_nowait(batch)
        stream = provider.events()
        try:
            await take_until(stream, "tool_call")
            await asyncio.wait_for(started.wait(), 2)
            session.incoming.put_nowait(N(tool_call_cancellation=N(ids=["running", "queued"]),
                                         server_content=N(interrupted=True)))
            await take_until(stream, "interrupted")
            session.incoming.put_nowait(call("next"))
            release.set()
            await take_until(stream, "tool_result")
            assert executed == ["running", "next"]
            assert [r["function_responses"][0].id for r in session.responses] == ["next"]
        finally:
            await stream.aclose()
    asyncio.run(scenario())


class _Scripted:
    def __init__(self, answers):
        self.answers = iter(answers)

    def accept_waveform(self, _):
        pass

    def is_speech_detected(self):
        return next(self.answers)


class _Observer:
    """Stands in for app.metrics.SessionMetrics; keeps what is recorded."""

    def __init__(self):
        self.rows = []

    def record(self, event, **fields):
        self.rows.append((event, fields))

    def speech_end(self, source):
        pass


def _with_observer(scenario):
    from app.metrics import active

    observer = _Observer()
    token = active.set(observer)
    try:
        asyncio.run(scenario())
    finally:
        active.reset(token)
    return [row for row in observer.rows if row[0] == "metric_vad_reopen"]


LOUD = b"\x00\x10" * 160


def test_a_guest_who_carries_on_before_any_reply_is_counted():
    """VAD_SILENCE_MS decides when a guest is "done". Whether 900 ms can come
    down depends on how often it is already too short — a guest who starts
    again before Emma has said a word was not done — and nothing recorded
    that: the next speech_started just reset pending_end in silence."""
    from app.config import settings

    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = LiveSession()
        provider._vad_gate = VadGate(_Scripted([True, False, True]),
                                     prefix_padding_ms=0, floor_grace_s=0)
        for _ in range(3):                    # start, end, start again
            await provider.send_audio(LOUD)

    rows = _with_observer(scenario)
    assert len(rows) == 1, rows
    assert rows[0][1]["silence_ms"] == settings.vad_silence_ms
    assert rows[0][1]["gap_ms"] >= 0


def test_a_new_question_after_her_reply_is_not_a_reopen():
    """The ordinary rhythm — she answered, then they spoke — must not be
    counted, or the number means nothing."""
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        provider._vad_gate = VadGate(_Scripted([True, False, True]),
                                     prefix_padding_ms=0, floor_grace_s=0)
        await provider.send_audio(LOUD)       # start
        await provider.send_audio(LOUD)       # end
        session.incoming.put_nowait(content(model_turn=N(parts=[N(inline_data=N(data=b"hi"))])))
        stream = provider.events()
        try:
            await take_until(stream, "audio")
        finally:
            await stream.aclose()
        await provider.send_audio(LOUD)       # the next question

    assert _with_observer(scenario) == []


def test_reasoning_text_with_no_audio_behind_it_never_reaches_the_screen():
    """2026-10-11 FAQ eval: one turn's output transcript carried 2,241 chars
    of the model's own planning ("1. **Analyze User Request**: ...") over
    7.5 s of audio. The transcript is a transcription of speech, so text far
    ahead of the audio is not speech: it is cut and logged, while a normal
    spoken reply passes untouched."""
    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        second = b"\x00" * (provider.output_sample_rate * 2)          # 1 s of 16-bit audio
        spoken = "ทางเดินน้ำตื้นอยู่โซนภายนอกค่ะ "
        leak = "1.  **Analyze User Request**: The user is asking about specific amenities. " * 30
        session.incoming.put_nowait(content(
            model_turn=N(parts=[N(inline_data=N(data=second * 3))]),
            output_transcription=N(text=spoken)))
        session.incoming.put_nowait(content(output_transcription=N(text=leak)))
        session.incoming.put_nowait(content(turn_complete=True))
        stream = provider.events()
        try:
            events = await take_until(stream, "turn_complete")
        finally:
            await stream.aclose()
        shown = "".join(e.text for e in events if e.kind == "assistant_transcript")
        assert shown.strip() == spoken.strip()
        assert "Analyze" not in shown and "**" not in shown
        assert provider._out_budget.dropped == 0          # reset for the next turn

    asyncio.run(scenario())


def test_the_transcript_budget_lets_real_speech_through():
    from app.providers.transcript_filter import TranscriptBudget

    budget = TranscriptBudget(48000)
    budget.add_audio(48000 * 10)                       # 10 s of audio
    thai = "โครงการของเราเป็นคอนโดมิเนียม Low-rise 8 ชั้น 6 อาคาร ย่านจอมเทียน เมืองพัทยาค่ะ " * 2
    assert budget.allow(thai) == thai and budget.dropped == 0     # ~170 chars in 10 s
    assert budget.allow("x" * 800) == "x" * (120 + 400 - len(thai))
    # held, not dropped (28 Nov): only the turn's end drops what no audio came for
    # (800: what is held stays under MAX_HELD_CHARS -- past it the turn cuts at once)
    assert budget.dropped == 0
    budget.close()
    assert budget.dropped == 800 - (120 + 400 - len(thai))
    budget.reset()
    assert budget.allow("สวัสดีค่ะ") == "สวัสดีค่ะ"          # opening words before any audio
    # Markdown is not speech: the rest of the turn is cut.
    budget.add_audio(48000 * 30)
    assert budget.allow("Let me check." + chr(10) * 2 + "1. **Analyze**") == ""
    assert budget.allow(" และสระว่ายน้ำ") == ""
    budget.reset()
    assert budget.allow("และสระว่ายน้ำ") == "และสระว่ายน้ำ"


def test_a_silent_verse_block_still_reaches_the_session_through_the_budget():
    """Review 12 Oct: the budget used to taint on a paragraph break, and the
    2026-08-26 verse block (one atomic chunk, no audio) was dropped whole --
    session.py never saw the chunk it keys `_respeak_silent_block` on, so the
    guest got silence instead of a respoken verse. Run through the real chain
    (filter, Thai spacing, budget) it must keep that shape: >= 2 newlines and
    >= 40 characters."""
    from app.providers.thai_spacing import ThaiSpacing
    from app.providers.transcript_filter import TranscriptBudget, TranscriptFilter

    block = chr(10) * 2 + '"เจสซี่ แม่งโคตรดิบ จิตใจซาดิสม์' + chr(10) + 'กูแร็ปกระแทกหน้า ไม่ต้องอ้อมค้อม"' + chr(10)
    budget = TranscriptBudget(48000)                 # no audio at all this turn
    shown = budget.allow(ThaiSpacing(enabled=True).feed(TranscriptFilter().feed(block)))   # as gemini.py
    assert shown.count(chr(10)) >= 2 and len(shown) >= 40, repr(shown)
    assert budget.dropped == 0


#: The pools_all story's Thai lines (stories.json) -- the answer the robot cut on 28 Nov.
_POOLS_ALL = ("ที่นี่มีสระทั้งกลางแจ้ง บนชั้น 3 และใต้ดินค่ะ สระหลักคือ Water Lagoon สระลากูนกลางโครงการ "
              "ลึกประมาณ 1.3 เมตร ข้างปีกอาคารมี Private Pool อีก 3 สระ ข้างลานเด็กเล่นมี Kid Pool "
              "สระเด็กสำหรับน้องๆ ชั้น 3 อาคาร A มี Sky Pool พื้นสระบางส่วนเป็นกระจก และชั้นใต้ดินมีสระในร่ม "
              "Aqua Cinema ต่อไปถึง Journey to Mars สระหลักกับ Private Pool รวมกันราว 2,157 ตารางเมตรค่ะ")


def _story_turn(monkeypatch, pieces, seconds_after):
    """One answer: `pieces` of transcript with 1 s of audio in the first message, then
    `seconds_after` messages of 1 s of audio each, then turn_complete. Returns the
    events and the turn-log rows."""
    from app import turnlog

    rows = []
    monkeypatch.setattr(turnlog, "record", lambda event, **f: rows.append((event, f)))

    async def scenario():
        provider = GeminiProvider("voice", "test")
        provider._session = session = LiveSession()
        second = b"\x00\x08" * provider.output_sample_rate          # 1 s of 16-bit audio
        session.incoming.put_nowait(content(model_turn=N(parts=[N(inline_data=N(data=second))]),
                                            output_transcription=N(text=pieces[0])))
        for piece in pieces[1:]:
            session.incoming.put_nowait(content(output_transcription=N(text=piece)))
        for _ in range(seconds_after):
            session.incoming.put_nowait(content(model_turn=N(parts=[N(inline_data=N(data=second))])))
        session.incoming.put_nowait(content(turn_complete=True))
        stream = provider.events()
        try:
            return await take_until(stream, "turn_complete")
        finally:
            await stream.aclose()

    return asyncio.run(scenario()), rows


def test_a_story_transcript_that_comes_ahead_of_her_voice_is_held_not_cut(monkeypatch):
    """Robot 28 Nov, Emma Event: pools_all's whole transcript came in the first
    second of a 26.6 s answer. The budget cut its last 92 characters for good:
    the caption lost its end, and with no piece after the last kept one the
    page's beat clock waited for turn_complete -- beats 3-7 fired together at
    the end, up to 15.4 s behind her (story_report lag_ms). Held text goes out
    as her audio comes, before that audio; nothing she said is dropped."""
    half = len(_POOLS_ALL) // 2
    events, rows = _story_turn(monkeypatch, [_POOLS_ALL[:half], _POOLS_ALL[half:]], 25)
    texts = [e.text for e in events if e.kind == "assistant_transcript"]
    assert "".join("".join(texts).split()) == "".join(_POOLS_ALL.split()), texts
    assert not [r for r in rows if r[0] == "transcript_overrun"], rows
    # ...and it goes out WITH her audio, not in one block at turn_complete: by her
    # 10th second all of it that 120 + 40/s allows is out (the page's clock needs
    # the pieces while she speaks -- a block at the end is the bug again)
    shown, seconds = 0, 0
    for event in events:
        if event.kind == "audio":
            seconds += 1
            if seconds == 10:
                break
        elif event.kind == "assistant_transcript":
            shown += len(event.text)
    allowed = min(len(_POOLS_ALL), 120 + 40 * 9)
    assert shown >= allowed - 20, (shown, allowed)


def test_the_planning_leak_is_still_cut_and_logged_at_the_turns_end(monkeypatch):
    """2,241 characters on 7.5 s of audio (the 11 Oct leak, no markdown in this one):
    held, never released past 120 + 40/s, dropped and logged when the turn ends."""
    leak = "The user is asking about specific amenities and I should call the search tool now. " * 27
    events, rows = _story_turn(monkeypatch, ["ทางเดินน้ำตื้นอยู่โซนภายนอกค่ะ ", leak], 6)
    shown = "".join(e.text for e in events if e.kind == "assistant_transcript")
    assert len(shown) <= 120 + 40 * 7 + 1, len(shown)
    overrun = [f for e, f in rows if e == "transcript_overrun"]
    assert overrun and overrun[0]["dropped"] >= len(leak) - 40 * 7 - 120, overrun


def test_a_plain_leak_does_not_push_her_answer_out():
    """Review 28 Nov: held text goes out first in, first out, so a planning leak
    with no markdown came out at 40 characters a second AHEAD of her real answer
    (2,000 plain characters, an 81-character answer: 420 leak shown, none of the
    answer). Past MAX_HELD_CHARS the turn is cut the old way and the answer shows
    once her audio makes room -- whether the leak comes in one piece or many."""
    from app.providers.transcript_filter import TranscriptBudget

    leak = "The user is asking about the pools so I should call the search tool. " * 30   # ~2,000
    answer = "สระหลักคือ Water Lagoon สระลากูนกลางโครงการ ลึกประมาณ 1.3 เมตร ข้างปีกอาคารมีสระส่วนตัวค่ะ"
    for pieces in ([leak], [leak[i:i + 100] for i in range(0, len(leak), 100)]):
        budget = TranscriptBudget(48000)                 # 1 s = 48,000 bytes
        shown = "".join(budget.allow(p) for p in pieces)
        assert shown == leak[:120], len(shown)
        budget.add_audio(48000 * 7)                      # 280 more characters of room
        assert budget.allow(answer) == answer
        assert budget.release() == ""
        budget.close()
        assert budget.dropped == len(leak) - 120


def test_the_budget_releases_in_pieces_not_per_word():
    from app.providers.transcript_filter import TranscriptBudget

    budget = TranscriptBudget(48000)                    # 1 s = 48,000 bytes
    assert budget.allow("ก" * 400) == "ก" * 120         # the slack only, before any audio
    budget.add_audio(4800)                             # 0.1 s = 4 more characters
    assert budget.release() == "", "four characters are not worth a message"
    budget.add_audio(48000)                            # +1.1 s in all = 44 characters
    assert budget.release() == "ก" * 44
    budget.add_audio(48000 * 30)
    assert budget.release() == "ก" * 236 and budget.release() == ""
    budget.close()
    assert budget.dropped == 0
