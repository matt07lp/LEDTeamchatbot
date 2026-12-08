"""
construir_lambda.py - Builds lambda_led.zip (the package for the AWS Lambda function).

    python construir_lambda.py

Contents: lambda_handler.py, servidor_led.py, almacen_dynamo.py, zona.py + tzdata.
boto3 is already included in the Lambda Python runtime, and the code needs no other package.
"""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

AQUI = Path(__file__).parent
ARCHIVOS = ["lambda_handler.py", "servidor_led.py", "almacen_dynamo.py", "zona.py"]
SALIDA = AQUI / "lambda_led.zip"


def construir() -> Path:
    build = AQUI / "_build_lambda"
    shutil.rmtree(build, ignore_errors=True)
    build.mkdir()
    subprocess.run([sys.executable, "-m", "pip", "install", "tzdata", "--target", str(build),
                    "--quiet", "--no-compile"], check=True)
    for nombre in ARCHIVOS:
        shutil.copy(AQUI / nombre, build / nombre)
    SALIDA.unlink(missing_ok=True)
    with zipfile.ZipFile(SALIDA, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(build.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(build))
    shutil.rmtree(build, ignore_errors=True)
    return SALIDA


if __name__ == "__main__":
    ruta = construir()
    print(f"Built {ruta.name} ({ruta.stat().st_size / 1024:.0f} KB)")
