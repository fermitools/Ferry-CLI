from argparse import Namespace
from shutil import copyfile
from pathlib import Path

import pytest
from requests import Session

from ferry_cli.helpers import auth
from ferry_cli.helpers.debug_level import DebugLevel

FAKE_CREDENTIAL_DATA = "fakecredential\n"


@pytest.fixture
def create_fake_credential(tmp_path):
    # Write a fake credential that will get deleted at the end of the calling test
    d = tmp_path / "fake_cred_dir"
    d.mkdir()
    t = d / "fake_cred_file"
    t.write_text(FAKE_CREDENTIAL_DATA)
    return str(t.absolute())  # Return the string since that's what we care about


@pytest.fixture
def token_file_name(monkeypatch):
    monkeypatch.setattr(auth, "geteuid", lambda: 42)
    return auth.default_token_file_name()


@pytest.mark.unit
def test_read_in_token(create_fake_credential):
    assert auth.read_in_token(create_fake_credential) == FAKE_CREDENTIAL_DATA.strip()


class TestGetDefaultTokenString:
    @pytest.mark.unit
    def test_get_default_token_string_bearer_token_val(self, monkeypatch):
        monkeypatch.setenv("BEARER_TOKEN", "randomtokenstring")
        assert auth.get_default_token_string() == "randomtokenstring"

    @pytest.mark.unit
    def test_get_default_token_string_bearer_token_file(
        self, create_fake_credential, monkeypatch
    ):
        monkeypatch.delenv("BEARER_TOKEN", raising=False)
        monkeypatch.setenv("BEARER_TOKEN_FILE", create_fake_credential)
        assert auth.get_default_token_string() == FAKE_CREDENTIAL_DATA.strip()

    @pytest.mark.unit
    def test_get_default_token_string_xdg_runtime_dir(
        self, create_fake_credential, token_file_name, monkeypatch
    ):
        fake_credential = create_fake_credential
        fake_cred_dir = str(Path(fake_credential).parent)
        copyfile(fake_credential, f"{fake_cred_dir}/{token_file_name}")
        monkeypatch.delenv("BEARER_TOKEN", raising=False)
        monkeypatch.delenv("BEARER_TOKEN_FILE", raising=False)
        monkeypatch.setenv("XDG_RUNTIME_DIR", fake_cred_dir)
        assert auth.get_default_token_string() == FAKE_CREDENTIAL_DATA.strip()

    @pytest.mark.unit
    def test_get_default_token_string_fallthrough(
        self, create_fake_credential, token_file_name, monkeypatch
    ):
        monkeypatch.delenv("BEARER_TOKEN", raising=False)
        monkeypatch.delenv("BEARER_TOKEN_FILE", raising=False)
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        fake_credential = create_fake_credential
        copyfile(fake_credential, f"/tmp/{token_file_name}")
        assert auth.get_default_token_string() == FAKE_CREDENTIAL_DATA.strip()


class TestGetDefaultCertPath:
    @pytest.mark.unit
    def test_get_default_cert_path_env(self, monkeypatch):
        monkeypatch.setenv("X509_USER_PROXY", "randompathtocert")
        assert auth.get_default_cert_path() == "randompathtocert"

    @pytest.mark.unit
    def test_get_default_cert_path(self, monkeypatch):
        monkeypatch.delenv("X509_USER_PROXY", raising=False)
        monkeypatch.setattr(auth, "geteuid", lambda: 42)
        assert auth.get_default_cert_path() == f"/tmp/x509up_u42"


class TestAuthToken:
    @pytest.mark.unit
    def test_AuthToken(self, create_fake_credential):
        s = Session()
        authorizer = auth.AuthToken(create_fake_credential)
        auth_session = authorizer(s)
        assert (
            auth_session.headers["Authorization"]
            == f"Bearer {FAKE_CREDENTIAL_DATA.strip()}"
        )

    @pytest.mark.unit
    def test_AuthToken_bad(self):
        s = Session()
        with pytest.raises(FileNotFoundError):
            auth.AuthToken(token_path="thispathdoesntexist")


class TestAuthCert:
    @pytest.fixture(autouse=True)
    def mock_DEFAULT_CA_DIR_as_cwd(self, monkeypatch, tmp_path):
        monkeypatch.setattr("ferry_cli.helpers.auth.DEFAULT_CA_DIR", str(tmp_path))
        monkeypatch.setattr(
            "ferry_cli.helpers.auth.get_default_cert_path", lambda x: str(tmp_path)
        )
        monkeypatch.setattr(
            "ferry_cli.helpers.auth.AuthCert.__init__.__defaults__",
            (None, str(tmp_path), False),
        )

    @pytest.mark.unit
    def test_AuthCert(self, create_fake_credential):
        s = Session()
        authorizer = auth.AuthCert(cert_path=create_fake_credential)
        auth_session = authorizer(s)
        assert Path(str(auth_session.cert)).read_text() == FAKE_CREDENTIAL_DATA
        assert auth_session.verify == auth.DEFAULT_CA_DIR

    @pytest.mark.unit
    def test_AuthCert_bad(self):
        with pytest.raises(FileNotFoundError):
            auth.AuthCert(cert_path="thispathdoesntexist")

    @pytest.mark.unit
    def test_AuthCert_capath_bad(self):
        with pytest.raises(FileNotFoundError):
            auth.AuthCert(ca_path="thispathdoesntexist")


class TestAuthNoop:
    @pytest.mark.unit
    def test_AuthNoop_noop(self):
        """Test that AuthNoop does not modify the session"""
        s = Session()

        authorizer = auth.AuthNoop()
        auth_session = authorizer(s)

        # Verify session was not modified
        assert auth_session is s  # Same session object

    @pytest.mark.unit
    def test_AuthNoop_debug(self, capsys):
        """Test that AuthNoop can print debug info"""
        s = Session()
        authorizer = auth.AuthNoop(debug=True)
        authorizer(s)
        captured = capsys.readouterr()
        assert "Dryrun mode: skipping authentication modification" in captured.out


@pytest.mark.unit
class TestSetAuthFromArgs:
    @pytest.fixture
    def mock_cert_auth(self, monkeypatch, tmp_path):
        """Mock AuthCert to avoid file existence checks"""
        from ferry_cli.helpers.auth import AuthCert

        # Create mock certs dir
        certs_dir = tmp_path / "certs"
        certs_dir.mkdir()

        original_init = AuthCert.__init__

        def mock_init(self, cert_path=None, ca_path=None, debug=False):
            self.debug = debug
            self.cert_path = str(certs_dir / "fake_cert.pem")
            self.ca_path = str(certs_dir)

        monkeypatch.setattr(AuthCert, "__init__", mock_init)

    @pytest.fixture
    def mock_token_auth(self, monkeypatch, create_fake_credential):
        """Mock token auth to avoid actual file read"""
        monkeypatch.setattr(auth, "read_in_token", lambda x, y=None: "fake_token")
        monkeypatch.setenv("BEARER_TOKEN", "fake_token_from_env")

    def test_set_auth_from_args_dryrun(self, mock_token_auth):
        """Test that --dryrun flag returns AuthNoop"""
        args = Namespace(
            auth_method="token",
            token_path=None,
            cert_path=None,
            ca_path=auth.DEFAULT_CA_DIR,
            debug_level=DebugLevel.NORMAL,
            dryrun=True,
        )
        authorizer = auth.set_auth_from_args(args)
        assert isinstance(authorizer, auth.AuthNoop)

    def test_set_auth_from_args_token(self, mock_token_auth):
        """Test that auth_method='token' returns AuthToken (when not dryrun)"""
        args = Namespace(
            auth_method="token",
            token_path=None,
            cert_path=None,
            ca_path=auth.DEFAULT_CA_DIR,
            debug_level=DebugLevel.NORMAL,
            dryrun=False,
        )
        authorizer = auth.set_auth_from_args(args)
        assert isinstance(authorizer, auth.AuthToken)

    def test_set_auth_from_args_cert(self, mock_cert_auth):
        """Test that auth_method='cert' returns AuthCert (when not dryrun)"""
        args = Namespace(
            auth_method="cert",
            token_path=None,
            cert_path=None,
            ca_path="/fake/ca/path",
            debug_level=DebugLevel.NORMAL,
            dryrun=False,
        )
        authorizer = auth.set_auth_from_args(args)
        assert isinstance(authorizer, auth.AuthCert)

    def test_set_auth_from_args_dryrun_with_token_method(self, mock_token_auth):
        """Test that --dryrun takes precedence over auth_method"""
        args = Namespace(
            auth_method="token",
            token_path=None,
            cert_path=None,
            ca_path=auth.DEFAULT_CA_DIR,
            debug_level=DebugLevel.NORMAL,
            dryrun=True,
        )
        authorizer = auth.set_auth_from_args(args)
        assert isinstance(authorizer, auth.AuthNoop)
        # Verify AuthNoop is used even when auth_method is token
        assert not isinstance(authorizer, auth.AuthToken)
