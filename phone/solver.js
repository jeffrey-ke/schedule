// OR-Tools CP-SAT, compiled to run in a page. One thread and a limit counted in work, not seconds, as in solve.py, so the same
// input gives the same plan every time. Without cuts, unlike solve.py: this build is then as good and much steadier. Over 97 ordinary
// problems the slowest took 1.1 s instead of 8, and over 8 crowded weeks 6 s instead of 33.
import { CpSolver, CpSolverStatus } from "cpsat-js/portable";
import { CpModelProtoSchema, CpSolverResponseSchema, SatParametersSchema, create, fromBinary, toBinary } from "cpsat-js/proto";

const PARAMETERS = toBinary(SatParametersSchema, create(SatParametersSchema, {
  numWorkers: 1, linearizationLevel: 2, cutLevel: 0, maxDeterministicTime: 2 }));

export const asBytes = model => toBinary(CpModelProtoSchema, model.toProto());

// Loads the solver, about 6 MB, once. Resolves to solver(model) -> { status, cost, seconds, value(variable) }.
// options: { locateFile } says where the page keeps cpsat.wasm.
export async function loadSolver(options) {
  const { module } = await CpSolver.create(options);  // its own solve() has no linearizationLevel, so call what's under it
  return model => {
    const started = performance.now();
    const put = bytes => { const at = module._malloc(bytes.length); module.HEAPU8.set(bytes, at); return at; };
    const problem = asBytes(model);
    const [a, b] = [put(problem), put(PARAMETERS)];
    let answer;
    try {
      const length = module._solve(a, problem.length, b, PARAMETERS.length, 0), at = module._get_result_ptr();
      answer = fromBinary(CpSolverResponseSchema, module.HEAPU8.slice(at, at + length));
      module._free_result();
    } finally {
      module._free(a);
      module._free(b);
    }
    return { status: CpSolverStatus[answer.status], cost: answer.objectiveValue, seconds: (performance.now() - started) / 1000,
             value: variable => Number(answer.solution[variable.index]) };
  };
}
