from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi_csrf_protect import CsrfProtect
from fastapi_csrf_protect.exceptions import CsrfProtectError
from pydantic_settings import BaseSettings

app = FastAPI()
top = Path(__file__).resolve().parent
template_obj = Jinja2Templates(directory=f"{top}/templates")


class CsrfSettings(BaseSettings):
    secret_key: str = "asecrettoeverybody"
    cookie_samesite: str = "none"
    cookie_secure: bool = True


@CsrfProtect.load_config
def get_csrf_config():
    return CsrfSettings()


@app.get("/")
def list_view(request: Request, csrf_protect: CsrfProtect = Depends()):
    post_url = request.app.router.url_path_for("new_list")
    csrf_token, signed_token = csrf_protect.generate_csrf_tokens()
    response = template_obj.TemplateResponse(
        request=request,
        name="home.html",
        context={"post_url": post_url, "csrf_token": csrf_token},
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@app.post("/new")
def new_list(request: Request):
    pass


@app.get("/health")
def healthcheck():
    return "ok"


@app.exception_handler(CsrfProtectError)
def csrf_protect_exception_handler(request: Request, exc: CsrfProtectError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})
