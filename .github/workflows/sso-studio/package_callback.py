"""Package the existing protected Tutor repair with the verified domain cutover."""
import inspect
from ops.openedx import studio_callback


def domain_check(application, uris, base_ok, query_ok, standard):
    # 561726ed changed CMS_HOST. Tutor 22.0.2 provisions this one named
    # confidential client for the non-interactive cms account.
    result = standard(uris, base_ok, query_ok)
    if result != 'unexpected_registration':
        return result
    legacy = 'https://studio.gravitasplus.com/complete/edx-oauth2/'
    if uris.split() != [legacy]:
        if not uris.split():
            return 'empty_registration'
        if len(uris.split()) > 1:
            return 'multiple_registrations'
        if uris.strip().startswith('https://studio.gravitasplus.com/'):
            return 'former_domain_different_path'
        if uris.strip().startswith('https://studio.graviquest.com/'):
            return 'current_domain_different_path'
        return result
    if (application.client_id != 'cms-sso' or application.name != 'cms-sso'
            or application.user is None or application.user.username != 'cms'
            or not application.user.is_active or application.user.has_usable_password()):
        return 'former_callback_wrong_service_account'
    print('GQ_CHECK=former_studio_https', flush=True)
    return 'missing_exact_callback'


def package():
    # The LMS shell receives Python over stdin. Its locked application row
    # is available only inside the existing site's transaction.
    policy = (inspect.getsource(studio_callback.classify) + '\n'
              + inspect.getsource(domain_check) + '\n'
              + 'standard = classify\n'
              + 'def classify(uris, base_ok, query_ok):\n'
              + '    return domain_check(app, uris, base_ok, query_ok, standard)\n')
    module = inspect.getsource(studio_callback)
    hook = 'inspect.getsource(classify)'
    if module.count(hook) != 1:
        raise ValueError('Unexpected Tutor packaging interface')
    compile(policy + studio_callback.CHECK, '<LMS check>', 'exec')
    # Only emit fixed classifications. Never forward Docker output or URI data.
    flags = "for flag in ('already_allowed',"
    if module.count(flags) != 1:
        raise ValueError('Unexpected Tutor report interface')
    diagnostic = ("for flag in ('former_studio_https', 'empty_registration', 'multiple_registrations', "
                  "'former_domain_different_path', 'current_domain_different_path', "
                  "'former_callback_wrong_service_account', 'already_allowed',")
    return module.replace(flags, diagnostic).replace(hook, repr(policy))


if __name__ == '__main__':
    print(package())
