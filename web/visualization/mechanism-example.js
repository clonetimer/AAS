/* The bundled demonstration uses the same two signals in both workbenches. */
const mechanismExample = {
  equipment: '合成执行器示例（非实测）',
  document: 'command_u 到 response_y 的响应存在动态滞后。\n\ncommand_u 到 response_y 的响应存在双侧饱和平台。',
  observations: [{name: 'command_u', unit: 'V'}, {name: 'response_y', unit: 'N'}],
  matches(input) {
    const m = input?.metadata;
    return input?.document === this.document && m?.equipment === this.equipment &&
      m.time_column === 'time_s' && m.context_column === 'mode' &&
      (m.label_column === 'label' || m.label_column === '') &&
      m.observations?.length === this.observations.length &&
      this.observations.every(expected => m.observations.some(
        actual => actual.name === expected.name && actual.unit === expected.unit
      ));
  }
};
