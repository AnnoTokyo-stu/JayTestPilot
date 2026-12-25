pipeline {
    agent { label 'linux-docker' }
    environment {
        JTP_CI_EVIDENCE_DIR = "artifacts/ci/build-${env.BUILD_NUMBER}"
    }
    options {
        disableConcurrentBuilds()
        timeout(time: 45, unit: 'MINUTES')
    }
    stages {
        stage('Static checks') {
            steps {
                script {
                    if (env.JTP_CI_URL && env.JTP_CI_CREDENTIALS_ID && !env.CHANGE_ID) {
                        withCredentials([string(credentialsId: env.JTP_CI_CREDENTIALS_ID, variable: 'JTP_CI_TOKEN')]) {
                            sh 'python3 scripts/report-ci.py jenkins pending || true'
                        }
                    }
                }
                sh 'bash scripts/ci-check.sh'
            }
        }
        stage('Product acceptance') {
            steps {
                sh 'bash scripts/ci-acceptance.sh'
            }
        }
    }
    post {
        always {
            junit testResults: "${env.JTP_CI_EVIDENCE_DIR}/run-*/pytest.xml", allowEmptyResults: true
            archiveArtifacts artifacts: "${env.JTP_CI_EVIDENCE_DIR}/run-*/**", allowEmptyArchive: true
            script {
                if (env.JTP_CI_URL && env.JTP_CI_CREDENTIALS_ID && !env.CHANGE_ID) {
                    withEnv(["JTP_JOB_OUTCOME=${currentBuild.currentResult.toLowerCase()}"]) {
                        withCredentials([string(credentialsId: env.JTP_CI_CREDENTIALS_ID, variable: 'JTP_CI_TOKEN')]) {
                            sh 'python3 scripts/report-ci.py jenkins "$JTP_JOB_OUTCOME" || true'
                        }
                    }
                }
            }
        }
    }
}
