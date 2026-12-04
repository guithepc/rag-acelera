from rag_acelera.admin_auth import SESSION_SECONDS, AdminAuth

NOW = 1_800_000_000.0


def _auth(user: str = "dono", password: str = "senha", clock: float = NOW) -> AdminAuth:
    return AdminAuth(user, password, secret="segredo", clock=lambda: clock)


def test_credentials_must_match_exactly() -> None:
    auth = _auth()

    assert auth.credentials_match("dono", "senha")
    assert not auth.credentials_match("dono", "Senha")
    assert not auth.credentials_match("Dono", "senha")
    assert not auth.credentials_match("", "")


def test_without_user_or_password_nothing_works() -> None:
    for auth in (_auth(user=""), _auth(password="")):
        assert not auth.enabled
        assert not auth.credentials_match("", "")
        assert not auth.session_valid(auth.new_session())


def test_session_lasts_until_it_expires() -> None:
    token = _auth().new_session()

    assert _auth(clock=NOW + SESSION_SECONDS - 1).session_valid(token)
    assert not _auth(clock=NOW + SESSION_SECONDS + 1).session_valid(token)


def test_tampered_or_garbage_sessions_are_refused() -> None:
    auth = _auth()
    expires, _, signature = auth.new_session().partition(".")

    assert not auth.session_valid(f"{int(expires) + 999999}.{signature}")
    assert not auth.session_valid(f"{expires}.{'0' * len(signature)}")
    assert not auth.session_valid("abc.def")
    assert not auth.session_valid("")
    assert not auth.session_valid(None)


def test_changing_the_password_ends_open_sessions() -> None:
    token = _auth().new_session()

    assert not _auth(password="nova-senha").session_valid(token)


def test_without_a_secret_sessions_die_with_the_process() -> None:
    token = AdminAuth("dono", "senha", clock=lambda: NOW).new_session()

    assert not AdminAuth("dono", "senha", clock=lambda: NOW).session_valid(token)
