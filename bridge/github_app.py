"""Repository-scoped GitHub App installation grants for Bridge push."""
import json
import re
import time

from core import BridgeError
from oidc import json_request

REPOSITORY = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')
REMOTE = re.compile(r'(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)')


class GitHubInstallation:
    def __init__(self, slug, app_id, installation_id, private_key, repositories):
        if (not re.fullmatch(r'[a-z0-9-]+', slug) or not app_id.isdecimal() or not installation_id.isdecimal()
                or not private_key or not isinstance(repositories, dict) or not repositories
                or any(not REPOSITORY.fullmatch(name) or type(number) is not int or number <= 0
                       for name, number in repositories.items())):
            raise ValueError('GitHub App needs a slug, IDs, signing configuration and allowed repository IDs')
        import jwt
        self.jwt = jwt
        self.slug = slug
        self.app_id = app_id
        self.installation_id = installation_id
        self._private_key = private_key
        self.repos = {name.casefold(): number for name, number in repositories.items()}

    @classmethod
    def from_env(cls, env):
        prefix = 'TABLET_GITHUB_APP_'
        values = [env.get(prefix + key, '') for key in ('SLUG', 'ID', 'INSTALLATION_ID', 'PRIVATE_KEY', 'REPOSITORIES')]
        if not any(values):
            return None
        return cls(*values[:4], json.loads(values[4]))

    @property
    def connect_url(self):
        return 'https://github.com/apps/' + self.slug + '/installations/new'

    def grant(self, remote):
        target = REMOTE.fullmatch(remote.strip())
        name = target.group(1).removesuffix('.git') if target else ''
        number = self.repos.get(name.casefold())
        if not number:
            raise BridgeError('This GitHub repository is outside the Bridge installation allowlist', 403)
        now = int(time.time())
        try:
            app_jwt = self.jwt.encode({'iat': now - 30, 'exp': now + 300, 'iss': self.app_id},
                                      self._private_key, algorithm='RS256')
            result = json_request(f'https://api.github.com/app/installations/{self.installation_id}/access_tokens',
                                  method='POST', data=json.dumps({
                                      'repository_ids': [number], 'permissions': {'contents': 'write'},
                                  }).encode(), headers={'Authorization': 'Bearer ' + app_jwt,
                                                        'Accept': 'application/vnd.github+json',
                                                        'Content-Type': 'application/json'})
        except (BridgeError, ValueError, self.jwt.PyJWTError) as exc:
            raise BridgeError('GitHub App installation did not grant repository write access', 403) from exc
        token = result.get('token')
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_=-]{20,512}', token):
            raise BridgeError('GitHub App returned an invalid installation grant', 502)
        return 'https://github.com/' + name + '.git', token
