# Profiling and Resolving Agentic System Failures

Bachelor thesis project (CSE3000, Research Project).

To run this project, first install your virtual environment. This project requires python 3.12.

Windows:
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

macOS / Linux:
```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```


The following files were copied from `delftdata/agenti-ai-guarantees`. Where they are edited is indicated in the code.

```
profiling-agentic-failures  
├── scripts  
│   ├── task_setup.py  
│   ├── render_topologies.py  
│   ├── execute_graph.py  
│   └── grade.py  
└── prompts  
    └── orchestrator_prompt.txt
```