"""python -m cortes servidor   -> painel + oficina + agendador"""
import os
import sys


def main() -> None:
    if sys.argv[1:] == ["servidor"]:
        import uvicorn
        uvicorn.run("cortes.web:app", host="0.0.0.0", port=int(os.getenv("PORTA", "8000")))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
