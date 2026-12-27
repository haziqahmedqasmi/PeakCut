"""The AI model list and Save-and-test, without the network: catalogs that list models for other endpoints are
filtered, every chosen model is tried, and failures say what happened instead of "The AI did not answer"."""
import os
import sys
import tempfile
from unittest.mock import patch

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-ai-catalog-")
os.environ.update(DATABASE_URL="", PEAKCUT_AI_PROVIDER="", PEAKCUT_AI_MODELS="", PEAKCUT_AI_KEY="",
                  PEAKCUT_AI_KEY_FILE="", PEAKCUT_AI_BASE_URL="", PEAKCUT_UPDATE_CHECK="0")
sys.path.insert(0, ".")
from studio import ai  # noqa: E402

fails = []


def check(name, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   got {got!r}"))
    ok or fails.append(name)


class R:
    def __init__(self, code, data):
        self.status_code, self._data, self.text = code, data, str(data)

    def json(self):
        return self._data


# ---- only models that serve chat completions are offered
CATALOG = {"data": [
    {"id": "acme/router-8b", "supported_endpoints": ["/v1/decisions", "/v1/systemone"]},
    {"id": "nvidia/nemotron-3.5-decision-8b", "supported_endpoints": ["/v1/decisions", "/v1/systemone"]},
    {"id": "nvidia/nemotron-3.5-chat-8b", "supported_endpoints": ["/v1/chat/completions"]},
    {"id": "nvidia/nemotron-3.5-bolt-e4b"},
    {"id": "nvidia/ai-synthetic-video-detector"},
    {"id": "nvidia/ising-calibration-1.5-31b"},
    {"id": "nvidia/nvclip"},
    {"id": "fastino/gliner2-pii"},
    {"id": "nvidia/llama-3.2-nv-embedqa-1b-v1"},
    {"id": "nvidia/llama-3.1-nemoguard-8b-topic-control"},
]}
with patch.object(ai.httpx, "get", return_value=R(200, CATALOG)):
    found = ai.list_models("nvidia", with_key="nvapi-test-key-1234567890")
check("only chat models are offered", found, ["nvidia/nemotron-3.5-chat-8b", "nvidia/nemotron-3.5-bolt-e4b"])
check("a model with a chat endpoint is kept even when its name is not a hint",
      "nvidia/nemotron-3.5-chat-8b" in found, True)
check("a model on another endpoint is left out", "acme/router-8b" in found, False)
check("the recommended model is one that can chat", ai.recommended(found), "nvidia/nemotron-3.5-chat-8b")

# TrustedRouter's list also has models that answer with pictures, video or sound
mixed = {"data": [{"id": "acme/writer-2", "architecture": {"output_modalities": ["text"]}},
                  {"id": "acme/painter-2", "architecture": {"output_modalities": ["image"]}},
                  {"id": "acme/both-2", "architecture": {"output_modalities": ["image", "text"]}},
                  {"id": "acme/unsaid-2", "architecture": None}]}
with patch.object(ai.httpx, "get", return_value=R(200, mixed)):
    check("a model that cannot answer in text is left out", ai.list_models("trustedrouter", with_key="sk-tr-test-1234567890"),
          ["acme/both-2", "acme/unsaid-2", "acme/writer-2"])

# A router lists many hundreds of models, and all of them can be picked
many = {"data": [{"id": f"maker-{n}/writer-{n}"} for n in range(1200)]}
with patch.object(ai.httpx, "get", return_value=R(200, many)):
    check("every model of a long list is offered", len(ai.list_models("trustedrouter", with_key="sk-tr-test-1234567890")), 1200)
endless = {"data": [{"id": f"maker/writer-{n}"} for n in range(ai.MOST_MODELS + 50)]}
with patch.object(ai.httpx, "get", return_value=R(200, endless)):
    check("a list without end is cut", len(ai.list_models("openrouter", with_key="sk-or-test-1234567890")), ai.MOST_MODELS)

# A plain list without endpoint metadata is untouched for services other than NVIDIA
plain = {"data": [{"id": "b-model"}, {"id": "a-model"}]}
with patch.object(ai.httpx, "get", return_value=R(200, plain)):
    check("a catalog without endpoint metadata is kept", ai.list_models("openai", with_key="sk-test-1234567890"),
          ["a-model", "b-model"])


def explains(text, model=""):
    e = ai.AIError(text)
    if model:
        e.model = model
    return ai.explain(e, "nvidia")


check("a plain 404 on the chat address says the model/account can't chat, not that the model name is unknown",
      explains("HTTP 404 404 page not found", "nvidia/nemotron-3.5-decision-8b"),
      lambda s: "404" in s and "doesn't know" not in s and "another model" in s and "Public API Endpoints" in s)
check("NVIDIA's account 404 explains account access",
      explains('HTTP 404 {"status":404,"detail":"Function \'e199\': Not found for account \'xyz\'"}', "nvidia/cosmos-reason2-8b"),
      lambda s: "Not found for account" not in s and "Public API Endpoints" in s and "another model" in s)
check("a retired model (410) says it is retired",
      explains('HTTP 410 {"title":"Gone","detail":"The model \'meta/llama\' has reached its end of life and is no longer available."}',
               "meta/llama-3.1-8b-instruct"),
      lambda s: 'retired "meta/llama-3.1-8b-instruct"' in s)
check("an unknown model is still called unknown",
      explains("HTTP 404 models/gemini-old is not found for API version v1beta, or is not supported for generateContent",
               "gemini-old"),
      lambda s: "doesn't know the model" in s and "Public API Endpoints" not in s)
check("an unreadable answer says so instead of 'The AI did not answer'",
      ai.explain(ai.Unreadable("The model sent back an empty answer.")), "The model sent back an empty answer.")
check("a non-JSON answer is explained",
      explains("The AI did not answer with JSON."),
      lambda s: "not with the JSON" in s and "another model" in s)

# ---- Save and test tries every chosen model, and a retired first one does not hide a working one
ai.save("nvidia", "bad-model, good-model", "", "nvapi-test-key-1234567890")
calls = []


def fake_call(model, *a, **k):
    calls.append(model)
    if model == "bad-model":
        raise ai.AIError('HTTP 404 {"status":404,"detail":"Function \'abc\': Not found for account \'xyz\'"}')
    return ["ok"], 3, 4


with patch.object(ai, "call", side_effect=fake_call):
    res = ai.test()
check("Save and test tries the next model when the first fails", (res["ok"], res["model"], res["tokens"], calls),
      (True, "good-model", 7, ["bad-model", "good-model"]))
check("a working fallback clears an earlier failure note", ai.problem["text"], "")

# When every model fails, the error is explained (and names the model that failed last)
ai.save("nvidia", "bad-model", "", "nvapi-test-key-1234567890")
with patch.object(ai, "call", side_effect=lambda model, *a, **k: (_ for _ in ()).throw(
        ai.AIError("HTTP 404 404 page not found"))):
    try:
        ai.test()
        raised = None
    except ai.AIError as e:
        raised = e
check("a failed test keeps the real error", raised is not None and "404" in str(raised), True)
check("...and explains it in the note on the pages",
      ai.problem["text"], lambda s: "Public API Endpoints" in s and "another model" in s)

ai.save("nvidia", "old-model", "", "nvapi-test-key-1234567890")
with patch.object(ai, "call", side_effect=ai.AIError(
        'HTTP 410 {"title":"Gone","detail":"The model \'old-model\' has reached its end of life and is no longer available."}')):
    try:
        ai.test()
    except ai.AIError:
        pass
check("the note names the model that failed", "old-model" in ai.problem["text"] and "retired" in ai.problem["text"],
      True)

print("ALL PASSED" if not fails else f"{len(fails)} failed")
import shutil  # noqa: E402
shutil.rmtree(os.environ["PEAKCUT_DATA"], ignore_errors=True)
sys.exit(1 if fails else 0)
