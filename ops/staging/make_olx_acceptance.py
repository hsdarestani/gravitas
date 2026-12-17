#!/usr/bin/env python3
"""Build a small original OLX course for private staging acceptance."""
import io
import sys
import tarfile
from pathlib import Path


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: make_olx_acceptance.py /path/to/acceptance.tar.gz')
    target = Path(sys.argv[1])
    if not target.name.endswith('.tar.gz'):
        raise SystemExit('Use a .tar.gz filename.')
    # The source organization is intentionally different from the destination.
    files = {
        'course/course.xml': '<course org="SourceOrg" course="Science101" url_name="QA"/>',
        'course/course/QA.xml': '<course display_name="GraviQuest OLX verification fixture"><chapter url_name="chapter"/></course>',
        'course/chapter/chapter.xml': '<chapter display_name="Evidence"><sequential url_name="section"/></chapter>',
        'course/sequential/section.xml': '<sequential display_name="Verification"><vertical url_name="unit"/></sequential>',
        'course/vertical/unit.xml': '<vertical display_name="Evidence unit"><html url_name="intro"/><problem url_name="check"/></vertical>',
        'course/html/intro.xml': '<html display_name="Evidence" filename="intro"/>',
        'course/html/intro.html': '<p>GraviQuest OLX acceptance: evidence precedes conclusions.</p><img src="/static/evidence.svg" alt="Evidence diagram"/>',
        'course/problem/check.xml': '<problem display_name="Check your reasoning"><p>What should precede a conclusion?</p><multiplechoiceresponse><choicegroup type="MultipleChoice"><choice correct="true">Evidence</choice><choice correct="false">Assumptions alone</choice></choicegroup></multiplechoiceresponse></problem>',
        'course/static/evidence.svg': '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><circle cx="50" cy="50" r="30" fill="#394e82"/></svg>',
        'course/policies/QA/policy.json': '{"course/QA":{"start":"2020-01-01T00:00:00Z","catalog_visibility":"both","course_visibility":"public","invitation_only":false}}',
        'course/policies/QA/grading_policy.json': '{"GRADER":[],"GRADE_CUTOFFS":{"Pass":0.5}}',
    }
    with target.open('xb') as output, tarfile.open(fileobj=output, mode='w:gz') as archive:
        for name, value in files.items():
            data = value.encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    print(target)


if __name__ == '__main__':
    main()
