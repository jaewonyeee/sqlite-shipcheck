# sqlite-shipcheck

[English](README.md) · [PROJ 검증 절차](docs/content.md) · [자동 검사 결과](https://github.com/jaewonyeee/sqlite-shipcheck/actions/workflows/checks.yml) · [MIT 라이선스](LICENSE)

앱이나 오프라인 지도에 넣을 SQLite 파일을 배포 전에 검사합니다.
기준표를 만들 때 `--content`를 추가하면 행 수가 같아도 값이 달라진 테이블을 찾습니다.

```sh
python3 -m sqlite_shipcheck reference.db --snapshot --content > reference.snapshot.json
python3 -m sqlite_shipcheck candidate.db --expect reference.snapshot.json
```

좌표 변환에 쓰이는 [PROJ의 실제 데이터베이스](docs/content.md)로 37개 테이블의 74,568행을 검사했습니다.

| 검사 대상 | 행 수만 검사 | 행 수와 내용 검사 |
| --- | --- | --- |
| 원본 | 통과 | 통과 |
| 별칭 17,551개의 순서만 바꾼 사본 | 통과 | 통과 |
| 단위 환산값 하나를 바꾼 사본 | 통과 | `unit_of_measure`에서 변경 감지 |

프로젝트 폴더에서 `python3 examples/verify_proj.py --download`로 재현할 수 있습니다.
이 예제만 PyPI에서 지정된 파일을 받습니다. 해시를 검증하고 임시 폴더에 데이터베이스만 풀어 검사합니다.

## 예제 실행

Python 3.11 이상과 SQLite 3.37 이상이 필요합니다. Python 표준 모듈인
`sqlite3`을 사용하며 검사 중 외부 서비스에 접속하지 않습니다.

```sh
git clone https://github.com/jaewonyeee/sqlite-shipcheck.git
cd sqlite-shipcheck
python3 examples/demo.py
```

예제는 임시 폴더에서 가상의 정류장 3개를 등록하고 기준표를 만든 뒤 한 개를 지웁니다.
같은 파일에 두 가지 검사를 실행합니다.

```text
PASS  tables=1  user_version=7  row_counts_checked=0
FAIL [row_count] Expected exactly 3 rows in "stops", found 2. Check the export.
```

첫 검사는 파일의 구조와 외래 키를 확인했습니다. 두 번째 검사는 기준표에 있는
정류장 3개 중 2개만 남은 것을 감지했습니다. 예제에서는 이 실패 메시지가 나와야 정상입니다.

## 내 파일 검사

**출처를 신뢰할 수 있고 쓰기 작업이 끝난 독립된 파일**에 사용하세요.
검사할 때 파일 크기만큼 임시 저장 공간이 필요합니다.

```sh
# 파일 구조와 외래 키 검사
python3 -m sqlite_shipcheck candidate.db

# 정상 파일에서 행 수만 담은 기준표 생성
python3 -m sqlite_shipcheck reference.db --snapshot > reference.snapshot.json

# 배포할 파일과 기준표를 비교하고 결과를 JSON으로 출력
python3 -m sqlite_shipcheck candidate.db --expect reference.snapshot.json --json
```

출력을 저장할 때 `>`는 기존 파일을 덮어씁니다. 새 파일명을 사용하세요.
배포 후보 파일에서 매번 기준표를 다시 만들면 이미 빠진 데이터를 놓칠 수 있습니다.
가상 환경에서 `python3 -m pip install .`로 설치하면 `sqlite-shipcheck` 명령으로도 실행할 수 있습니다.

### 기준표 작성

아래 예에서는 데이터 버전 7, 지역 2개, 정류장 최소 3개를 요구합니다.

```json
{
  "user_version": 7,
  "tables": {
    "regions": {"rows": 2},
    "stops": {"min_rows": 3}
  }
}
```

- `user_version`은 앱이 지정한 정수입니다. `user_version`과 `tables` 중 하나 이상을 지정합니다.
- `rows`는 정확한 행 수, `min_rows`는 허용할 최소 행 수입니다. 테이블마다 하나만 씁니다.
- 테이블 이름은 대소문자까지 일치해야 합니다. 기준표에 없는 테이블도 허용합니다.
- `--snapshot --content`로 만든 기준표에는 테이블마다 `sha256` 값이 들어갑니다.
  `--expect`가 이 값을 읽고 자동으로 내용을 비교합니다.
- 특정 테이블의 내용 변경을 허용하려면 해당 테이블의 `sha256`만 지우세요.
  `min_rows`와 `sha256`은 함께 쓸 수 없습니다.
- 내용 검사에는 열 이름과 순서, 값과 자료형, 중복 횟수가 반영됩니다.
  행 순서와 암묵적인 `rowid`는 무시합니다. 전체 행을 읽고 정렬용 임시 공간을 추가로 사용합니다.

| 종료 코드 | 의미 | 조치 |
| --- | --- | --- |
| 0 | 요청한 검사 통과 | 행 수까지 비교했는지 결과에서 확인합니다. |
| 1 | 파일 또는 기준표 검사 실패 | 원본 데이터와 내보내기 과정을 점검합니다. |
| 2 | 검사 미완료 | 파일 권한, 임시 공간, 기준표 형식과 SQLite 버전을 확인합니다. |

자동 배포에서는 종료 코드가 0일 때만 다음 단계로 진행하세요.
`--json` 결과의 `table_count`는 일반 테이블 수, `tables_counted`는 행 수를 센 테이블 수입니다.
`tables_hashed`는 내용까지 검사한 테이블 수입니다.

## 검사 범위와 주의점

- 같은 이름에 `-wal`, `-shm`, `-journal`이 붙은 파일이 있으면 비어 있어도 중단합니다.
  [WAL 파일](https://sqlite.org/wal.html#the_wal_file)에 커밋된 데이터가 남아 있을 수 있습니다.
  원본과 함께 보존하고 [SQLite 백업 기능](https://sqlite.org/backup.html)으로 새 파일을 만드세요.
  이미 분리된 로그의 존재는 확실히 판별할 수 없습니다.
- 원본은 읽기만 합니다. SQLite는 별도 임시 폴더의 복사본을 열어 페이지 크기와 수,
  무결성, 외래 키를 검사합니다. 검사가 끝나면 복사본을 정리합니다.
- 일반 사용자 테이블이 하나 이상 있어야 합니다. 뷰, 가상 테이블, 내부 테이블과
  가상 테이블의 보조 테이블은 행 수 비교에서 제외합니다.
- 이 도구는 비정상 종료 후 복구나 악성 파일 분석을 위한 도구가 아닙니다.
  [보안 안내](SECURITY.md)와 [기여 방법](CONTRIBUTING.md)을 참고하세요.
