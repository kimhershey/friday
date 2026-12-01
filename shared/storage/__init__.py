"""
@file __init__.py
@description Data Storage 어댑터(CMN-STORE) — 로컬 파일 저장소 구현과 저장 키 규칙입니다.
@module shared.storage

저장 키(`keys`)는 인터페이스(`shared.ports.data_storage`)도 쓰므로, 서로 물리지 않게
이 패키지는 하위 모듈을 미리 불러오지 않습니다.
"""
