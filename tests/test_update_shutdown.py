"""Update acknowledgement and production process exit, not just release download."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from anime_hub import updates


@pytest.mark.parametrize('mode',['saved','no_ack','wrong_token','visible','wrong_path','reused_pid'])
def test_windows_helper_recovers_only_acknowledged_originating_process(tmp_path,monkeypatch,mode):
    installed=tmp_path/'installed'/'AniVault.exe';installed.parent.mkdir();installed.touch()
    setup=tmp_path/'download'/'setup.exe';setup.parent.mkdir();setup.write_bytes(b'installer')
    calls=[]
    with monkeypatch.context() as patch:
        patch.setattr(sys,'frozen',True,raising=False);patch.setattr(sys,'executable',str(installed))
        patch.setenv('LOCALAPPDATA',str(tmp_path/'profile'))
        patch.setattr(subprocess,'Popen',lambda args,**kw:calls.append((args,kw)))
        ticket=updates.launch_installer_after_exit(setup,hashlib.sha256(setup.read_bytes()).hexdigest())
    if mode!='no_ack':
        if mode=='wrong_token':ticket={**ticket,'token':'wrong'}
        updates.acknowledge_shutdown(ticket)
    args,kw=calls[0];script=base64.b64decode(args[-1]).decode('utf-16le')
    # The real helper script executes against process/installer fixtures; never
    # stop a real process or launch a real installer during this regression.
    script=script.replace('Add-Type -AssemblyName System.Windows.Forms',"throw $message")
    fixture=r'''
$script:stopped=@();$script:installs=0;$script:restarted=$false
$script:original=[pscustomobject]@{Id=[int]$env:ANIVAULT_UPDATE_PID;Path=$env:ANIVAULT_UPDATE_APP;MainWindowHandle=0;StartTime=(Get-Date).AddHours(-1)}
$script:original | Add-Member ScriptMethod WaitForExit {param($timeout) return $timeout -ne 30000}
function Get-Process {
 [CmdletBinding()]param([int]$Id,[string]$Name)
 if($PSBoundParameters.ContainsKey('Name')){return}
 $value=$script:original.PSObject.Copy()
 if($env:TEST_UPDATE_MODE -eq 'visible'){$value.MainWindowHandle=1}
 if($env:TEST_UPDATE_MODE -eq 'wrong_path'){$value.Path='C:\another\AniVault.exe'}
 if($env:TEST_UPDATE_MODE -eq 'reused_pid'){$value.StartTime=Get-Date}
 $value
}
function Stop-Process {[CmdletBinding()]param([int]$Id,[switch]$Force);$script:stopped+= $Id}
function Start-Process {
 [CmdletBinding()]param([string]$FilePath,[string[]]$ArgumentList,[string]$WindowStyle,[string]$WorkingDirectory,[switch]$Wait,[switch]$PassThru)
 if($FilePath -eq $env:ANIVAULT_UPDATE_FILE){$script:installs++;[pscustomobject]@{ExitCode=0}}
 else{$script:restarted=$true}
}
'''
    # Reused PID fixture returns a different start time on the second query.
    fixture=fixture.replace("$value=$script:original.PSObject.Copy()","$script:queries++;$value=$script:original.PSObject.Copy()")
    fixture=fixture.replace("if($env:TEST_UPDATE_MODE -eq 'reused_pid')", "if($env:TEST_UPDATE_MODE -eq 'reused_pid' -and $script:queries -gt 1)")
    assertions=r'''
if($env:TEST_UPDATE_MODE -eq 'saved'){
 if($script:stopped.Count -ne 1 -or $script:installs -ne 1 -or -not $script:restarted){throw 'Recovery failed'}
}else{
 if($script:stopped.Count -ne 0 -or $script:installs -ne 0 -or $script:restarted){throw 'Unsafe recovery'}
}
'''
    wrapped=fixture+"\ntry {\n"+script+"\n} catch { if($env:TEST_UPDATE_MODE -eq 'saved'){throw} }\n"+assertions+'\nexit 0\n'
    result=subprocess.run([args[0],'-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(wrapped.encode('utf-16le')).decode()],env={**kw['env'],'TEST_UPDATE_MODE':mode},capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
    assert setup.exists()==(mode!='saved')


def test_production_exit_ignores_lingering_secondary_window_and_saves_first(tmp_path):
    code=r'''
import sys,sqlite3
from pathlib import Path
from PySide6.QtWidgets import QWidget
from PySide6.QtCore import QTimer
from anime_hub import app
folder=Path(sys.argv[1]);app.APP_DIR=folder;app.CRASH_LOG=folder/'crash.log'
original=app.Window.__init__
def initialize(self):
 original(self)
 self.db.set_setting('shutdown_persistence_test','saved')
 self._update_handoff={'path':str(folder/'ready.json'),'pid':123,'token':'test'}
 # This top-level window would defeat implicit last-window shutdown.
 self.lingering=QWidget();self.lingering.show()
 QTimer.singleShot(3300,self.close)
app.Window.__init__=initialize
app.Window.resume_metadata_jobs=lambda *a,**kw:None
app.Window.check_airing_updates=lambda *a,**kw:None
app.Window._submit_discover_job=lambda *a,**kw:None
sys.exit(app.run())
'''
    env={**os.environ,'QT_QPA_PLATFORM':'offscreen','LOCALAPPDATA':str(tmp_path/'local')}
    # A real process must exit; a unit test that only closes a widget misses this.
    result=subprocess.run([sys.executable,'-c',code,str(tmp_path/'profile')],env=env,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr
    assert json.loads((tmp_path/'profile'/'ready.json').read_text())['ready']
    c=__import__('sqlite3').connect(tmp_path/'profile'/'anime_hub.db')
    assert c.execute("SELECT value FROM settings WHERE key='shutdown_persistence_test'").fetchone()[0]=='saved'
    assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok';c.close()


def test_shutdown_ack_waits_for_background_profile_writer(tmp_path,monkeypatch):
    import threading,time,sqlite3
    from PySide6.QtWidgets import QApplication
    from anime_hub import app
    monkeypatch.setattr(app,'APP_DIR',tmp_path/'profile');w=app.Window();started=threading.Event();finish=threading.Event()
    target=tmp_path/'ready.json';w._update_handoff={'path':str(target),'pid':123,'token':'test'}
    def write():
        started.set();finish.wait(3)
        c=sqlite3.connect(w.db_path)
        with c:c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('pending_write','committed')")
        c.close()
    w._discover_queue_worker.submit('shutdown-write',write)
    assert started.wait(2)
    w.close();assert not target.exists() and not w._shutdown_complete
    finish.set();deadline=time.monotonic()+3
    while not w._shutdown_complete and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert w._shutdown_complete and target.exists()
    c=sqlite3.connect(w.db_path);assert c.execute("SELECT value FROM settings WHERE key='pending_write'").fetchone()[0]=='committed';c.close()
