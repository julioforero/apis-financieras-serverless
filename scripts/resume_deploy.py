"""Continuar desde Eventarc, sin builds ni cambios IAM en recursos anteriores.

serviceusage.services.use: roles/serviceusage.serviceUsageConsumer para el usuario.
No se autoasigna. Para eventos DIRECTOS Pub/Sub no se necesita eventarc.eventReceiver.
La cuenta del trigger necesita run.invoker en la funcion; el creador necesita
Eventarc create y iam.serviceAccounts.actAs sobre la identidad del trigger.
Referencia: https://cloud.google.com/eventarc/docs/roles-permissions
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request


class Resume:
    def __init__(self, root=None):
        self.root = Path(root or Path(__file__).resolve().parents[1])
        self.state = self.root / '.state'
        self.project = os.environ.get('PROJECT_ID', 'transglobal-gcp-pr')
        self.region = os.environ.get('REGION', 'us-central1')

    def gc(self, *args):
        result = subprocess.run(['gcloud', '--project=' + self.project, '--quiet',
                                 '--format=json', *args], capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
        return json.loads(result.stdout) if result.stdout.strip() else None

    def sa(self, kind):
        return f'academico-{kind}@{self.project}.iam.gserviceaccount.com'

    def recorded(self, tag):
        return tag in (self.state / 'created').read_text().splitlines()

    def check_state(self):
        if (self.state / 'manifest').read_text().splitlines() != [self.project, self.region]:
            raise RuntimeError('Manifiesto no coincide con proyecto/region; no se modifica.')
        for tag in ('api', 'function', 'topic', 'database', 'sa:eventarc', 'sa:gateway'):
            if not self.recorded(tag):
                raise RuntimeError('Falta recurso base en manifiesto: ' + tag)
        pending = self.state / 'pending'
        if pending.exists() and pending.read_text().strip() not in {'trigger', 'gateway-api', 'config', 'gateway', 'key'}:
            raise RuntimeError('Operacion pendiente fuera del alcance de reanudacion.')

    def permissions(self):
        # POST de consulta IAM: no concede permisos ni modifica la politica.
        token = subprocess.run(['gcloud', 'auth', 'print-access-token'], check=True,
                               capture_output=True, text=True).stdout.strip()
        request = urllib.request.Request(
            f'https://cloudresourcemanager.googleapis.com/v1/projects/{self.project}:testIamPermissions',
            data=json.dumps({'permissions': ['serviceusage.services.use', 'eventarc.triggers.create']}).encode(),
            headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=30) as response:
            granted = set(json.load(response).get('permissions', []))
        if 'serviceusage.services.use' not in granted:
            raise RuntimeError('Su usuario necesita roles/serviceusage.serviceUsageConsumer en ' + self.project +
                               '. Solicite la concesion a un administrador; el script no modifica IAM de proyecto.')
        if 'eventarc.triggers.create' not in granted:
            raise RuntimeError('Su usuario necesita eventarc.triggers.create (p. ej. roles/eventarc.developer), '
                               'y iam.serviceAccounts.actAs sobre academico-eventarc.')
        print('Permiso serviceusage.services.use comprobado. eventarc.eventReceiver no es necesario para Pub/Sub directo.')

    def validate(self, tag, obj):
        if tag == 'trigger':
            expected_topic = f'projects/{self.project}/topics/academico-eventos-financieros'
            run = obj.get('destination', {}).get('cloudRun', {})
            filters = {x['attribute']: x['value'] for x in obj.get('eventFilters', [])}
            valid = (run.get('service') == 'academico-funcion' and run.get('region') == self.region and
                     run.get('path', '/') in ('', '/') and
                     filters == {'type': 'google.cloud.pubsub.topic.v1.messagePublished'} and
                     obj.get('transport', {}).get('pubsub', {}).get('topic') == expected_topic and
                     obj.get('serviceAccount') == self.sa('eventarc'))
        elif tag == 'config':
            valid = (obj.get('gatewayConfig', {}).get('backendConfig', {}).get('googleServiceAccount') == self.sa('gateway')
                     and obj.get('state') == 'ACTIVE')
        elif tag == 'gateway':
            valid = obj.get('apiConfig', '').endswith('/apis/academico-finanzas/configs/academico-v1') and obj.get('state') == 'ACTIVE'
        elif tag == 'key':
            targets = obj.get('restrictions', {}).get('apiTargets', [])
            valid = len(targets) == 1 and targets[0].get('service') == self.managed_service
        else:
            valid = True
        if not valid:
            raise RuntimeError(f'{tag} existente no coincide con la demo; no se actualiza ni se reemplaza.')

    def ensure(self, tag, name, list_args, describe_args, create_args):
        rows = self.gc(*list_args)
        if not isinstance(rows, list):
            raise RuntimeError('Listado no reconocido: ' + tag)
        exists = any(row.get('name', '').rstrip('/').split('/')[-1] == name for row in rows)
        pending = self.state / 'pending'
        pending_tag = pending.read_text().strip() if pending.exists() else None
        if not exists:
            if self.recorded(tag):
                raise RuntimeError(f'{tag} registrado pero ausente: revisar manualmente; no se recrea.')
            if pending_tag not in (None, tag):
                raise RuntimeError('Resolver primero el paso pendiente: ' + pending_tag)
            pending.write_text(tag + '\n')
            self.gc(*create_args)
        obj = self.gc(*describe_args)
        self.validate(tag, obj)
        # Registrar solo creacion propia o reconciliar el paso interrumpido conocido.
        if not exists or pending_tag == tag:
            if not self.recorded(tag):
                with (self.state / 'created').open('a') as out:
                    out.write(tag + '\n')
            if pending.exists() and pending.read_text().strip() == tag:
                pending.unlink()
        return obj

    def check_backend(self, name, kind, caller):
        service = self.gc('run', 'services', 'describe', name, '--region=' + self.region)
        if service.get('spec', {}).get('template', {}).get('spec', {}).get('serviceAccountName') != self.sa(kind):
            raise RuntimeError(name + ': identidad inesperada; no se cambia.')
        ready = any(x.get('type') == 'Ready' and str(x.get('status')).lower() == 'true'
                    for x in service.get('status', {}).get('conditions', []))
        if not ready:
            raise RuntimeError(name + ': servicio no Ready; no se redespliega.')
        policy = self.gc('run', 'services', 'get-iam-policy', name, '--region=' + self.region)
        bindings = policy.get('bindings', [])
        if any({'allUsers', 'allAuthenticatedUsers'} & set(x.get('members', [])) for x in bindings):
            raise RuntimeError(name + ': binding publico encontrado; revisar manualmente.')
        if not any(x['role'] == 'roles/run.invoker' and not x.get('condition') and
                   'serviceAccount:' + self.sa(caller) in x.get('members', []) for x in bindings):
            raise RuntimeError(f'{name}: falta roles/run.invoker para {self.sa(caller)} en este servicio. '
                               'Solicite ese binding especifico; no se cambian servicios existentes automaticamente.')
        return service['status']['url']

    def run(self, test=False):
        self.check_state()
        self.permissions()
        backend = self.check_backend('academico-api', 'api', 'gateway')
        self.check_backend('academico-funcion', 'funcion', 'eventarc')
        self.gc('pubsub', 'topics', 'describe', 'academico-eventos-financieros')
        self.gc('firestore', 'databases', 'describe', '--database=academico-eventos')
        region = '--location=' + self.region
        self.ensure('trigger', 'academico-eventos-trigger', ['eventarc', 'triggers', 'list', region],
                    ['eventarc', 'triggers', 'describe', 'academico-eventos-trigger', region],
                    ['eventarc', 'triggers', 'create', 'academico-eventos-trigger', region,
                     '--destination-run-service=academico-funcion', '--destination-run-region=' + self.region,
                     '--event-filters=type=google.cloud.pubsub.topic.v1.messagePublished',
                     f'--transport-topic=projects/{self.project}/topics/academico-eventos-financieros',
                     '--service-account=' + self.sa('eventarc')])
        if self.recorded('trigger'):
            subprocess.run(['bash', str(self.root / 'scripts/configure-retries.sh')], check=True)
        spec = (self.root / 'gateway/openapi.yaml').read_text().replace('${BACKEND_URL}', backend)
        rendered = self.state / 'openapi.yaml'
        rendered.write_text(spec)
        api = self.ensure('gateway-api', 'academico-finanzas', ['api-gateway', 'apis', 'list'],
                    ['api-gateway', 'apis', 'describe', 'academico-finanzas'],
                    ['api-gateway', 'apis', 'create', 'academico-finanzas'])
        self.ensure('config', 'academico-v1', ['api-gateway', 'api-configs', 'list', '--api=academico-finanzas'],
                    ['api-gateway', 'api-configs', 'describe', 'academico-v1', '--api=academico-finanzas'],
                    ['api-gateway', 'api-configs', 'create', 'academico-v1', '--api=academico-finanzas',
                     '--openapi-spec=' + str(rendered), '--backend-auth-service-account=' + self.sa('gateway')])
        self.ensure('gateway', 'academico-gateway', ['api-gateway', 'gateways', 'list', region],
                    ['api-gateway', 'gateways', 'describe', 'academico-gateway', region],
                    ['api-gateway', 'gateways', 'create', 'academico-gateway', region,
                     '--api=academico-finanzas', '--api-config=academico-v1'])
        self.managed_service = api['managedService']
        enabled = self.gc('services', 'list', '--enabled')
        if not any(x.get('config', {}).get('name') == self.managed_service for x in enabled):
            if not self.recorded('gateway-api'):
                raise RuntimeError('Managed service preexistente deshabilitado; no se modifica.')
            self.gc('services', 'enable', self.managed_service)
        self.ensure('key', 'academico-cliente', ['services', 'api-keys', 'list'],
                    ['services', 'api-keys', 'describe', 'academico-cliente', '--location=global'],
                    ['services', 'api-keys', 'create', '--key-id=academico-cliente',
                     '--display-name=academico-cliente', '--api-target=service=' + self.managed_service])
        if test:
            python = self.root / '.venv/bin/python'
            env = os.environ | {'PYTHON': str(python) if python.exists() else sys.executable}
            subprocess.run(['bash', str(self.root / 'scripts/test-e2e.sh')], env=env, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--test', action='store_true', help='Ejecutar integracion despues de completar Gateway')
    args = parser.parse_args()
    try:
        Resume().run(args.test)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
