# Content DataOps Pipeline

콘텐츠 데이터의 품질을 **자동 검증 + 사람 검수**로 보장하는 파이프라인 모음. 두 개의 모듈이 같은 원칙을 서로 다른 데이터에 적용한다.

| 모듈 | 데이터 | 하는 일 | 상태 |
|---|---|---|---|
| [QA Flag Pipeline](#qa-flag-pipeline) (`src/`, `main.py`) | 남이 만든 대량 데이터 (조례 11,000+ rows) | 신뢰도 점수 기반 플래그로 고위험 행을 골라 사람이 먼저 검수 | 동작 중, pytest (CI에서 실행) |
| [Grammar Graph](grammar_graph/README.md) (`grammar_graph/`) | 직접 만든 영어 학습 콘텐츠 | 문법 선수학습 그래프(YAML DAG)와 문항을 CI로 검증하고 로드맵 자동 생성 | 프로토타입 1 (그래프, 검증기, CI 완료 / 동사 체인 문항 51개 검수 완료) |

**공통 원칙**
- 기계가 확인할 수 있는 것은 CI로 자동 검증한다 (스키마, 순환, 정합성, 테스트).
- 내용이 맞는지는 사람이 검수하고, 검수 기록을 남긴다 (human-in-the-loop).
- LLM이 만든 데이터는 승인 전에는 쓰지 않는다.

**CI**: `CI` (QA 모듈: flake8, pytest, Docker 빌드) / `graph-validate` (그래프 모듈: 스키마, 순환, 도달성, 문항 태그, 로드맵 최신 여부) / `commit-message` (커밋 제목 형식)
**CD**: `main`에서 테스트 통과 후 `ghcr.io/kim-kyoungyeon/content-dataops-pipeline` 이미지를 GHCR에 게시

---

# QA Flag Pipeline

Automated QA validation pipeline for large-scale regulatory data processing.

> **Problem**: 228개 지자체 × 50개 항목(11,000+ rows)의 조례 데이터를 
> 제한된 검수 인력으로 전수 확인하는 것이 불가능한 상황에서, LLM이 생성한 
> 데이터의 환각/오매칭을 사람이 놓치는 리스크가 있었습니다.
>
> **Approach**: 모든 행을 동일하게 검수하는 대신, 신뢰도 점수 기반 
> 플래그로 고위험 데이터를 분리해 사람이 우선 검토하도록 설계했습니다.
> (risk-based triage, human-in-the-loop)
>
> **Result**: 검수 인력이 8명에서 2차 검수 2명, 최종 1명으로 줄어드는 상황에서 약 2주 안에 전체 행을 처리했습니다(현장 업무 기준이며, 시간 단축률을 따로 측정한 값은 아닙니다). pytest 테스트는 CI에서 실행합니다.

## diagram 

```mermaid
graph LR
    subgraph Input["Input"]
        RAW[(Excel 11K rows)]
    end

    subgraph Pipeline["5-Stage Pipeline"]
        S1[1. Load & Filter]
        S2[2. Standardize]
        S3[3. Autofill H→E]
        S4[4. Generate Flags]
        S5[5. Export]
    end

    subgraph Flags["Flag System"]
        F1[EMPTY_DE 1.0]
        F2[WEAK_E 0.9]
        F3[AMBIG 0.6]
        F4[AI_FILLED 0.85]
        F5[OK]
    end

    subgraph Output["Output"]
        OUT1[(flagged.xlsx)]
        OUT2[(final.xlsx)]
    end

    subgraph CICD["CI/CD"]
        GHA[GitHub Actions]
        TST["pytest (CI에서 실행)"]
    end

    RAW --> S1 --> S2 --> S3 --> S4 --> S5
    S4 --> F1 & F2 & F3 & F4 & F5
    S5 --> OUT1 & OUT2
    GHA --> TST

    style F1 fill:#e74c3c,color:#fff
    style F5 fill:#27ae60,color:#fff
    style TST fill:#2ecc71,color:#fff
```

 

    
## Features

- **Flag Generation**: Detect data quality issues with confidence scores

각 플래그는 신뢰도 점수(0.6~1.0)를 가지며, 점수가 높을수록 사람 검토 우선순위가 높습니다.

  - EMPTY_DE: Completely unreviewed rows
  - WEAK_E: Insufficient evidence
  - AMBIG: Ambiguous cases
  - ATTACH: Attachment references
  - LAW_FIX: Law/regulation changes
  - NUM_FIX: Numeric value changes
  - AI_FILLED: Auto-filled from AI

- **Label Standardization**: Normalize D column variations
- **Auto-fill**: Fill empty E columns from AI-extracted data (H column)
- **Pipeline Orchestration**: Run all stages in order with progress tracking
- **Metrics (미연결)**: `src/metrics.py`에 prometheus-client 계측 모듈(runs/rows/flags/duration)이 있지만, 아직 파이프라인 실행 경로에 연결되지 않아 실행해도 지표가 기록되지 않습니다. 자세한 상태는 [Metrics](#metrics) 참조.
- **Logging**: 콘솔 로그(사람이 읽는 형식). JSON 포매터는 `src/logging_utils.py`에 있지만 CLI에서 켜는 옵션은 아직 없습니다.

## Installation

```bash
git clone https://github.com/kim-kyoungyeon/content-dataops-pipeline.git
cd content-dataops-pipeline
pip install -r requirements.txt
```

## Quick Start

```bash
# Run pipeline
python main.py sample_data/sample_input.xlsx

# With options
python main.py sample_data/sample_input.xlsx --output-dir ./results --range 1-1 1-3

# Skip autofill, output as JSON
python main.py sample_data/sample_input.xlsx --no-autofill --json
```

번들 샘플(`sample_data/sample_input.xlsx`)은 `tools/make_sample.py`로 만든 가상 데이터입니다. 기본 실행은 20행 중 13행, `--range 1-1 1-3`은 12행 중 6행을 플래그합니다. 등급 규칙과 행 구성은 [sample_data/README.md](sample_data/README.md) 참조.

## CLI Options

| Option | Description |
|--------|-------------|
| `-o, --output-dir` | Output directory (default: output) |
| `--format` | Output format: xlsx or csv |
| `--no-standardize` | Skip label standardization |
| `--no-autofill` | Skip auto-fill from AI data |
| `--no-flag` | Skip flag generation |
| `--range START END` | Filter by item range (e.g., 4-1 5-2) |
| `-c, --config` | Custom config file path |
| `--json` | Output results as JSON |
| `-v, --verbose` | Verbose output |
| `-q, --quiet` | Errors only |

## Pipeline Stages
```
Input Excel
    |
    v
[1. Load] -- Read Excel file
    |
    v
[2. Filter] -- Optional: filter by item range
    |
    v
[3. Standardize] -- Normalize D column labels
    |
    v
[4. Autofill] -- Fill E from AI data (H column)
    |
    v
[5. Flag] -- Generate validation flags
    |
    v
[6. Export] -- Save flagged + final Excel
    |
    v
Output Files
```

## Project Structure

```
content-dataops-pipeline/
├── src/
│   ├── __init__.py
│   ├── config.py           # YAML config loader
│   ├── flag_generator.py   # Flag detection with confidence
│   ├── standardize.py      # D column normalization
│   ├── autofill.py         # E column auto-fill
│   ├── data_merger.py      # Merge/diff utilities
│   ├── pipeline.py         # Orchestrator
│   ├── logging_utils.py    # Structured logging
│   └── metrics.py          # Prometheus metrics (파이프라인 미연결)
├── config/
│   └── config.yaml         # Configuration
├── tests/
│   ├── test_flag_generator.py
│   ├── test_standardize.py
│   ├── test_pipeline.py
│   └── test_sample_data.py
├── tools/
│   └── make_sample.py      # 가상 샘플 생성 (고정 시드)
├── sample_data/
│   ├── README.md           # 가상 데이터·등급 규칙 설명
│   └── sample_input.xlsx
├── main.py                 # CLI entry point
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── requirements.txt
└── README.md
```

## Configuration

Edit `config/config.yaml`:

```yaml
columns:
  city: "도시명"
  item: "항목명"
  status: "이상유무 및 수정값"    # D column
  content: "조항내용"            # E column
  ai_content: "조항내용.1"       # H column (AI)

validation:
  min_content_length: 40
  min_ai_content_length: 30
```

## Development

```bash
# Install dev dependencies
make install

# Run tests
make test

# Run linter
make lint

# Build Docker image
make docker-build

# Run in Docker
make docker-run
```

## Docker

게시된 이미지는 다음처럼 받을 수 있습니다. (`main`에 머지되고 테스트가 통과한 뒤에 GHCR에 올라갑니다.)

```bash
docker pull ghcr.io/kim-kyoungyeon/content-dataops-pipeline:latest
```

```bash
# Build
mkdir -p output
docker build -t content-dataops-pipeline .

# Run (샘플은 마운트, 결과 파일은 호스트의 ./output 에 저장)
docker run --rm \
  -v "$(pwd)/sample_data:/app/sample_data:ro" \
  -v "$(pwd)/output:/app/output" \
  content-dataops-pipeline \
  sample_data/sample_input.xlsx --output-dir /app/output
```

## Metrics

> **현재 상태: 미연결.** 아래 지표는 `src/metrics.py`에 정의만 되어 있고, `src/pipeline.py`와 `main.py`가 이 모듈을 호출하지 않아 실행 시 기록되지 않습니다. `/metrics` HTTP 엔드포인트를 여는 코드도 없습니다.

`src/metrics.py`에 정의된 지표:

- `qa_pipeline_runs_total{status}` - Total pipeline runs
- `qa_pipeline_rows_total` - Rows processed
- `qa_pipeline_flags_total{flag_type}` - Flags generated
- `qa_pipeline_stage_seconds{stage}` - Stage duration

`docker-compose.yml`의 `monitoring` 프로필(`make monitoring`)은 Prometheus와 Grafana 컨테이너를 띄우지만, `monitoring/prometheus.yml`이 수집하려는 `qa-pipeline:8000/metrics`는 현재 존재하지 않습니다. Grafana 대시보드나 데이터 소스 설정도 레포에 없습니다.

이 파이프라인은 한 번 실행하고 끝나는 배치 작업이라 15초 간격 scrape 방식과 맞지 않습니다. 연결은 실행이 끝날 때 지표를 Pushgateway로 보내거나 node_exporter textfile로 쓰는 방식으로 할 계획입니다(이후 작업).

## API Usage

```python
from src import run_pipeline, FlagType, process_dataframe

# Run full pipeline
result = run_pipeline("input.xlsx", output_dir="output")
print(f"Flagged: {result.final_stats['flagged_rows']} rows")

# Or use individual components
import pandas as pd
from src.flag_generator import process_dataframe, get_flag_statistics

df = pd.read_excel("input.xlsx")
flagged_df = process_dataframe(df)
stats = get_flag_statistics(df)
```

## Tech Stack

| Component | Technology |
|-----------|------------|
| Language | Python 3.10+ |
| Data | pandas, openpyxl |
| Config | PyYAML |
| Testing | pytest |
| Metrics | prometheus-client (모듈만 있음, 파이프라인 미연결) |
| Container | Docker |
| CI | GitHub Actions (pytest, flake8, graph-validate) |
| CD | `main`에서 테스트 통과 후 GHCR에 Docker 이미지 게시 |

## Roadmap (QA Flag Pipeline)

- **Phase B**: FastAPI + Streamlit 검수 현황 대시보드
- **Phase C**: 멀티 LLM 교차 검증 (Claude/GPT/gemini API) + 자동 리포트
- **Phase D**: Airflow 스케줄링 기반 정기 실행 자동화
