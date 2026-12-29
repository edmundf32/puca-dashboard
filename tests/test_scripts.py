import glob
import os
import subprocess

import pytest

from conftest import ROOT


@pytest.mark.parametrize("path", sorted(glob.glob(ROOT + "/*.sh") + glob.glob(ROOT + "/server/*.sh")))
def test_script_parses(path):
    subprocess.run(["sh", "-n", path], check=True)


@pytest.mark.parametrize("key_exit", [0, 1])
def test_new_key(tmp_path, key_exit):
    unit = tmp_path / ".config/systemd/user/soloist.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nEnvironmentFile=%h/.config/puca/soloist.env\n"
                    "ExecStart=/usr/local/bin/soloist --device-name Puca --api-key ${SOLOIST_API_KEY}\n")
    log = tmp_path / "log"
    (tmp_path / "bin").mkdir()
    for name in ("soloist", "systemctl", "sudo", "sleep"):
        tool = tmp_path / "bin" / name
        code = key_exit if name == "soloist" else 0
        tool.write_text('#!/bin/sh\necho "%s $*" >> %s\nexit %d\n' % (name, log, code))
        tool.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), PATH="%s:%s" % (tmp_path / "bin", os.environ["PATH"]))
    result = subprocess.run(["sh", ROOT + "/server/new-key.sh"], env=env, capture_output=True)
    calls = log.read_text().splitlines()
    # the player must be stopped before the key is saved, or its data folder is locked
    assert calls.index("systemctl --user stop soloist") < calls.index("soloist setup-api-key")
    if key_exit:
        assert result.returncode != 0 and "--api-key" in unit.read_text()
        assert calls[-1] == "systemctl --user start soloist"
    else:
        assert result.returncode == 0 and "--api-key" not in unit.read_text()
        assert "systemctl --user restart soloist" in calls
