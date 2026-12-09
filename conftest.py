"""Root pytest configuration, owned by the frameworks (release validation) team.

It loads the rvl plugin, which does nothing unless one of these is set:
  RVL_COVERAGE_MAP=path  record which minisnow files each test executes
  RVL_RESULTS=path       record each test's outcome and duration as JSON
  RVL_CHAOS=1            make the deliberately flaky demo test actually flaky
"""

pytest_plugins = ["rvl.pytest_plugin"]
