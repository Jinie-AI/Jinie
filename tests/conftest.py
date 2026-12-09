"""Keep regression tests away from the configured live project database."""
import pytest

@pytest.fixture(autouse=True)
def isolate_live_database(monkeypatch, request):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    if not request.module.__name__.endswith("test_firebase_auth"):
        monkeypatch.delenv("FIREBASE_WEB_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def fast_builds(monkeypatch):
    # Browser behaviour tests are exercised by test_behaviour_tests_run_in_build; skip them elsewhere for speed.
    monkeypatch.setenv("JINIE_BEHAVIOUR_TESTS", "0")


@pytest.fixture(autouse=True)
def no_code_model_inference(monkeypatch):
    # The real code model takes minutes on CPU and a failed card would call the paid repair API; tests that
    # exercise the code-model path replace code_candidate themselves.
    from modules.compiler import compiler
    monkeypatch.setenv("JINIE_OPENAI_REPAIR", "0")
    monkeypatch.setenv("JINIE_PHONE_LINK", "0")  # never open the same-Wi-Fi phone server from tests
    monkeypatch.setattr(compiler, "code_candidate", lambda *_args, **_kw: None)


@pytest.fixture(autouse=True)
def offline_images(monkeypatch):
    # Product-photo search (Openverse) is a network call; tests exercise it with a fake search instead.
    monkeypatch.setenv("JINIE_IMAGE_SEARCH", "0")
