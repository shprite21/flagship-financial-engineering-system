import {test} from 'node:test';
import assert from 'node:assert/strict';
import {addEconomicEvidenceGates} from '../lib/flagship/survival.ts';

test('add an editable, idempotent gate template while keeping existing thresholds', () => {
  const existing = {layer: 2, metric: 'test_drawdown_magnitude', operator: '<=', threshold: .12, severity: 'WARN'};
  const config = {seed: 99, layers: [1, 2, 5], gates: [existing]};
  const result = addEconomicEvidenceGates(JSON.stringify(config));
  assert.deepEqual(result.gates[0], existing);
  assert.deepEqual(result.layers, config.layers);
  assert.equal(result.seed, 99);
  assert.deepEqual(result.gates.map(g => g.metric), [
    'test_drawdown_magnitude', 'test_effective_observations', 'test_sharpe_degradation', 'test_return_at_3x',
  ]);
  assert.deepEqual(addEconomicEvidenceGates(JSON.stringify(result)), result);
});

test('report invalid current config instead of discarding it', () => {
  assert.throws(() => addEconomicEvidenceGates('{"gates": false}'), /JSON array/);
  assert.throws(() => addEconomicEvidenceGates('[]'), /JSON object/);
  const oversized = {gates: Array.from({length: 60}, (_, i) => ({layer: 1, metric: 'test'+i}))};
  assert.throws(() => addEconomicEvidenceGates(JSON.stringify(oversized)), /limit of 60 gates/);
});
