"""El puente de galería no debe cargar motores de IA al arrancar."""
import json
import os
from pathlib import Path
import subprocess
import sys


def test_gui_api_import_is_lightweight_in_clean_process():
    root = Path(__file__).resolve().parents[1]
    code = (
        'import json,sys; import visionai.gui_web.api; '
        'print(json.dumps({name: name in sys.modules '
        'for name in ("torch", "open_clip", "cv2")}))'
    )
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root / 'src')
    result = subprocess.run([sys.executable, '-c', code], cwd=root,
                            env=env, text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == {'torch': False, 'open_clip': False, 'cv2': False}
