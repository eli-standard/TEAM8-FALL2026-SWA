#Report



#4.a

In general, our `fuzz.py` generates 500 test cases for each helper function and seeds them into the function then compares the expected output to the generated output. We used an kept seed 42 arbitrarily for the sake of reproducability. 

Six functions passed every case. `keyMiner` and `getValuesRecursively` which traverse nested dictionaries and lists which leaves are scalars such as numbers, booleans, empty strings, and non-ASCII text. The checks confirm the path to a planted value and the order in which values are visited. `checkIfWeirdYAML`, `checkIfValidHelm`, `readYAMLAsStr`, and `count_initial_comment_line` use generated paths and temporary YAML files. Those inputs vary path markers, preambles, comment counts, and LF/CRLF line endings. 

The `getKeyRecursively` function should report every key once at the depth of the dictionary that holds it, and it failed 323 cases. Testing found that aftergoing to a nested value the depth counter stays incremented, so later keys are reported deeper than they are. For example, a key whose value is a list of scalars is skipped, and a key whose value is a list of dictionaries is recorded again for each dictionary.

The `getValsFromKey` function should return every value stored under a repeated key name, including a match nested inside an earlier match, and it failed 150 cases. We found that a match actually stops the search inside that value, so the nested match is not reported.

The function `getSingleDict4MultiDocs` should merge documents and keep every value, and it failed 192 cases. We found that an empty list document throws an index out of range error, and a colliding key whose `.YAML.DOC.N` suffix is already present overwrites the earlier value.

Finally, the `find_json_path_keys` function returns the expected path list, and tt failed 144 cases. The second time an ordinary key appears, its list of paths is replaced by a single string, so the earlier paths are lost. For example, in one case, `spec` becomes the string `.spec` where three separate paths were expected.

You can run the fuzzer by running `python fuzz.py` from the KubSec-master directory. Note that you'll have to have ruamel.yaml installed to actually run this.


#4.b

Here is what each forensic log we added will output for each function

- `checkParseError` - failure type and the parse outcome
- `loadMultiYAML` - document count and the parse outcome
- `checkIfWeirdYAML` - path and the classification outcome
- `checkIfValidK8SYaml` - path and the classification outcome
- `checkIfValidHelm` - path and the classification outcome
- `readYAMLAsStr` - character count
- `count_initial_comment_line` - header line count
- `getSingleDict4MultiDocs` - merged key count
- `getYAMLFiles` (in graphtaint) - number of directories and files, counted by type
- `getSHFiles` (in graphtaint) - number of directories and files, counted by type

The records omit YAML contents. The smoke test verified all ten distinct events, and all 23 existing parsing tests passed locally.

To run the forensinc tests, run `python verify_forensics.py`from the KubeSec-master directory

#4.c
For the CI job we started with getting the dependencies needed to run the tests that were in the repo. These dependencies just had to be found by seeing what files the tests relied on and seeing what dependencies those had. We decided to go out of the way a little and add RUFF as a lint check to the actions. Eli added this as he uses it for work, and, in general, running a basic linter is good practice especially at the start of a CI job. RUFF has a few rules for syntax/undefined names that will fail that job, and there is also a second run that just reports other warnings and outputs them without fully failling it. The CI job will fail every time because of this, but we decided to keep it just as a bit of extra practice. We added the already existing tests (TEST_SCANNING, TEST_INTEGRATION, TEST_GRAPH, TEST_PARSING), but since those first three will fail due to the lack of the required constants (they have a local path not available to us) we used the continue-on-error flag which will continue to the next job instead of stopping so the hypothetical user would be able to see everything wrong at once instead of having to run the ci job multiple time just to figure out each test would fail.


During this project - especially in the fuzzing section - we had to do a lot of slow digging and tracing through functions to see what could possibly go wrong in them. This digging
has helped build our skills in careful code reviewing, but also helped us develop the general skill of tracing through an unknown codebase and gaining an understanding of where the flow of data is. In general, building a fuzzer and running seeded tests as well as adding the forensic tests somewhat ingrained in us good practices to be doing while developing as doing all of this afterwards is much more difficult. 