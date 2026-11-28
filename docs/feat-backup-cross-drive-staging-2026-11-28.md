# 크로스 드라이브 DB 백업 로컬 SSD 스테이징 검증·이동 저장 (`BACKUP_DIR=D:\LANOVEL_Backups`)

- **작업 일자:** 2026-11-28
- **대상 범위:** `.env`, `server/backup_utils.py`, `.gitignore`, `tests/test_db_safety_guards.py`

## 1. 배경 및 원인
- **C: 디스크 용량 압박:** `C:`(SSD)의 잔여 공간이 37.3 GB인 상태에서 `server/backups/` 내 백업 5개(각 약 3.1 GB)가 15.5 GB를 점유하고 있었습니다.
- **D: HDD 무결성 검사 병목:** `.env`에 `BACKUP_DIR=D:\LANOVEL_Backups`를 설정해 물리적으로 분리된 `D:`(SATA HDD, 여유 406.0 GB)로 백업 대상 경로를 이관했으나, `create_unified_backup()`이 대상 폴더에 `.tmp` 백업을 직접 생성한 뒤 `PRAGMA integrity_check`를 수행하면 3.1 GB 파일의 B-Tree·인덱스 랜덤 I/O가 HDD에서 극도로 느려지는 문제가 확인되었습니다.
- **잔여 저널 정리 필요:** 백업본이 원본 WAL 상태로 복제될 때 `-wal`/`-shm` 사이드카 파일이 함께 생성되는 현상도 단일 파일(`DELETE` 모드) 정규화로 정리할 필요가 있었습니다.

## 2. 적용 내역

### 2.1 환경 설정 및 기존 최신 백업 이관
- `.env`에 `BACKUP_DIR=D:\LANOVEL_Backups`를 추가하여 `settings.backup_dir`이 `D:\LANOVEL_Backups`를 가리키도록 설정했습니다.
- 기존 `C:\LANOVEL\server\backups`의 최신 백업본(`translations_backup_20261128_182631.db`, 3,268,403,200 bytes)을 `D:\LANOVEL_Backups`로 안전 복사(`-Force` 미사용)한 뒤, `settings.backup_dir`, 파일 크기, `get_db_metrics()` 일치(`(1734798, 1767920, 1795852672)`)를 검증했습니다.

### 2.2 크로스 드라이브 로컬 SSD 스테이징 검증 후 순차 이동 저장 (`server/backup_utils.py`)
1. **`_is_same_filesystem(path_a, path_b)` 추가:**
   - Windows에서는 `os.path.splitdrive()` 드라이브 문자를 비교하고, 그 외/UNC 경로는 존재하는 상위 경로의 `os.stat().st_dev`로 동일 파일시스템 여부를 판별합니다.
2. **`perform_sqlite_backup(src_path, dst_path)` 정규화:**
   - `src_conn.backup(dst_conn)` 완료 후 `src_conn.close()`를 먼저 닫고, 백업본(`dst_conn`)에 `PRAGMA journal_mode=DELETE`를 적용해 단일 파일 백업본으로 정규화합니다.
3. **`_transfer_verified_backup(staged_path, dst_path, chunk_size=8*1024*1024)` & `_cleanup_sqlite_temp_files(base_path)` 추가:**
   - 로컬 스테이징에서 `PRAGMA integrity_check == "ok"` 검증이 끝난 백업 파일을 대상 디스크의 `.tmp` 경로로 8 MB 단위 순차 스트리밍 복사한 뒤 `flush()` + `os.fsync()` + 크기 검증을 거쳐 `os.replace()`로 원자적 교체합니다.
   - 전송 실패 또는 크기 불일치 시 대상 `.tmp`를 즉시 정리하여 깨진 파일이 남지 않도록 차단합니다.
4. **`create_unified_backup(..., staging_dir=None)` 연동:**
   - 소스 DB와 `backup_dir`이 다른 드라이브이거나 `staging_dir`이 별도 지정된 경우, 소스 DB와 같은 드라이브(SSD)의 `.backup_staging` 디렉토리에서 백업 생성 및 `PRAGMA integrity_check`를 끝낸 뒤 대상 디스크로 이동·저장합니다(동일 드라이브 시 기존 인플레이스 `.tmp` 방식 유지).
   - `chk_conn`에 `try/finally: chk_conn.close()`를 적용하고 `finally` 블록에서 `_cleanup_sqlite_temp_files()`를 호출해 Windows 파일 락 및 스테이징 잔여물을 방지합니다.
   - 반환 딕셔너리에 `staged_locally: bool` 필드를 추가했습니다.
5. **`.gitignore` 업데이트:**
   - `/server/.backup_staging/`을 Git 추적 제외 목록에 추가했습니다.

## 3. 테스트 및 검증 결과
`tests/test_db_safety_guards.py`에 아래 3종의 격리 단위 테스트를 추가하고 관련 테스트 묶음을 실행했습니다.
- `test_cross_drive_staged_backup_verifies_locally_then_moves`: WAL 모드 DB 백업 시 로컬 스테이징 검증 후 대상 폴더에 `DELETE` 모드 단일 파일로 저장되고 스테이징/대상 `.tmp` 및 `-wal`/`-shm` 잔여물이 없음을 확인.
- `test_cross_drive_staged_backup_failure_leaves_dest_untouched`: 전송 `IOError` 및 손상 파일(`PRAGMA integrity_check` 실패) 시 대상 폴더와 스테이징 폴더가 깨끗하게 유지됨을 확인.
- `test_is_same_filesystem_windows_drive_detection`: `C:\` vs `D:\` 및 동일 드라이브 경로 판별 확인.

```powershell
C:\LANOVEL\venv\Scripts\pytest.exe tests/test_db_safety_guards.py tests/test_character_fixer.py tests/test_snapshot_sync.py tests/test_sync_integrity_fixes.py -v
# -> 31 passed in 2.91s
```
