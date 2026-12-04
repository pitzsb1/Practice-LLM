---
name: verify-neutral-news-agent
description: NO OTHER LAND 실습 복사본의 Streamlit 기동, 다섯 화면의 탐색, 저장 데이터와 오프라인 Replay를 기존 테스트로 검증할 때 사용한다.
---

# NO OTHER LAND 실행 검증

1. 프로젝트 루트의 `AGENTS.md`와 `README.md`의 실행 절을 읽는다. `data/processed/`와 `outputs/`가 있는지 확인한다. 여기에 보관된 실험 결과는 기존 UI와 Replay에서 사용한다.
2. README의 네 의존성 파일을 갖춘 Python 3.11 환경을 선택한다. 아래 명령의 `python`은 그 환경의 인터프리터다. 테스트는 공급자 키를 불러오지 않은 셸에서 실행한다. 대시보드 통합 테스트는 다섯 화면, 보관 사건, API 호출 없는 Replay를 확인한다.

   ```bash
   PYTHONPATH=src:. HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -q
   ```

3. 같은 프로젝트 루트에서 Streamlit을 시작하고, 별도 터미널에서 상태 응답이 `ok`인지 확인한다. 8508이 사용 중이면 빈 포트를 선택하고 두 명령에 동일하게 적용한다. 검증이 끝나면 검증을 위해 시작한 서버를 종료한다.

   ```bash
   PYTHONPATH=src:. HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8508 --server.headless true --browser.gatherUsageStats false
   curl -fsS http://127.0.0.1:8508/_stcore/health
   ```

4. 테스트 건수와 결과, Streamlit 상태, Replay 확인 범위를 기록한다. Live 기능은 외부 공급자와 별도 자격증명을 사용하는 실행이므로 로컬 검증 범위와 구분해 기록한다.
