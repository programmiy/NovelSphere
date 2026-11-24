import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.platforms import (
    fetch_all_alphapolis_chapters as _adapter_fetch_all_alphapolis_chapters,
    fetch_all_hameln_chapters as _adapter_fetch_all_hameln_chapters,
    fetch_all_novelup_chapters as _adapter_fetch_all_novelup_chapters,
    fetch_all_syosetu_chapters as _adapter_fetch_all_syosetu_chapters,
    fetch_episodes_for_work as _adapter_fetch_episodes_for_work,
    parse_kakuyomu,
)

router = APIRouter()


class TocUrl(BaseModel):
    toc_url: str


def fetch_all_syosetu_chapters(start_url: str, headers: dict, cookies: dict):
    return _adapter_fetch_all_syosetu_chapters(start_url, headers, cookies, http_get=requests.get)


def fetch_all_novelup_chapters(start_url: str, headers: dict):
    return _adapter_fetch_all_novelup_chapters(start_url, headers, http_get=requests.get)


def fetch_all_alphapolis_chapters(start_url: str, headers: dict):
    return _adapter_fetch_all_alphapolis_chapters(start_url, headers, http_get=requests.get)


def fetch_all_hameln_chapters(start_url: str, headers: dict):
    return _adapter_fetch_all_hameln_chapters(start_url, headers, http_get=requests.get)


@router.post(
    "/api/import-toc",
    tags=["TOC Importer"],
    summary="목차 가져오기",
    description="Kakuyomu, Syosetu, NovelUp, Alphapolis 또는 Hameln URL에서 목차(Table of Contents)를 가져옵니다."
)
def import_toc(item: TocUrl):
    return _adapter_fetch_episodes_for_work(item.toc_url, http_get=requests.get)


__all__ = [
    "router",
    "TocUrl",
    "import_toc",
    "parse_kakuyomu",
    "fetch_all_syosetu_chapters",
    "fetch_all_novelup_chapters",
    "fetch_all_alphapolis_chapters",
    "fetch_all_hameln_chapters",
]