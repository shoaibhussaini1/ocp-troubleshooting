// Mirrors .gitlab-ci.yml. Needs Docker on the agent; swap the image for your internal mirror if required.
pipeline {
  agent { docker { image 'python:3.12-slim' } }
  options { timeout(time: 15, unit: 'MINUTES') }
  environment {
    PIP_CACHE_DIR = "${WORKSPACE}/.cache/pip"
    HOME = "${WORKSPACE}"
    // PIP_INDEX_URL = 'https://nexus.example.internal/repository/pypi/simple'
  }
  stages {
    stage('Install') {
      steps { sh 'pip install -q -r requirements-dev.txt' }
    }
    stage('Validate config') {
      steps {
        sh '''
          python -c "import tomllib,glob; [tomllib.load(open(f,'rb')) for f in glob.glob('config/*.toml')]"
          python -c "import json; [json.load(open(f)) for f in ['.devin/config.json']]"
          PYTHONPATH=src python -c "from ocp_troubleshooter.config import load_config; print(load_config().clusters.keys())"
        '''
      }
    }
    stage('Test') {
      steps { sh 'python -m pytest -q' }
    }
    stage('Token budget') {
      steps { sh 'python scripts/token_budget.py' }
    }
  }
}
