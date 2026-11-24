import {diagnosticExample} from '../factorDiagnosticExample';

export default {
  parameters: {...diagnosticExample.parameters, risk: 'lagged_volatility'},
  input: {...diagnosticExample.input, risk: 'lagged_volatility'},
};
