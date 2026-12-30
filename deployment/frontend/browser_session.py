"""Tab-scoped session restoration; no credentials in URLs or localStorage.

Only an opaque, expiring API session token and a registration request UUID are
kept in sessionStorage. The API revalidates the token before restoring identity.
Browser storage is untrusted; neither roles nor profile data are restored from it.
"""
from pathlib import Path

import streamlit as st


_bridge = st.components.v2.component(
    "mooccubex.browser_session",
    js=Path(__file__).with_name("browser_session.js").read_text(encoding="utf-8"),
)


def browser_session(command):
    result = _bridge(
        data=command,
        default={"result": None},
        on_result_change=lambda: None,
        key="browser_session_bridge",
    )
    return result.result
