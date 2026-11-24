"""Collect the original brief, study designs and recorded measurements for a closing review."""


def freeze_conclusion_inputs(records):
    nodes = {item['id']: item for item in records.items('node')}
    evidence = []
    hypotheses = []
    criteria = []
    for item in records.items('evidence'):
        kind = item.get('kind')
        if item.get('quality') != 'verified' or kind in {
            'StageReflection', 'StageIteration', 'StageReport', 'ResearchReport', 'BranchRecord', 'SavedFactor',
        }:
            continue
        node = nodes.get(item.get('node_id'), {})
        if kind == 'StageHypothesis':
            artifact = records.get('artifact', item['artifact_id'])
            content = artifact['content']
            specifications = [{key: spec[key] for key in ('factor_id', 'factor_name', 'qlib_expression',
                              'expected_direction') if key in spec} for spec in content.get('factor_specifications', [])]
            hypotheses.append({'id': artifact['id'], 'node_id': item.get('node_id'), 'iteration': node.get('iteration'),
                               'evidence_ids': [item['id']], 'content': {'factor_specifications': specifications,
                                                                         'expected_effect': content.get('expected_effect')}})
            observations = item.get('observations', {})
            item = {**item, 'observations': {key: observations[key] for key in ('expressions', 'factors', 'required_fields')
                                             if key in observations}}
        elif node.get('proposal_id'):
            # Only the approved contract for this very execution can describe its prospective criteria.
            proposal = records.get('proposal', node['proposal_id'])
            if proposal.get('status') == 'approved' and proposal.get('execution_id') == node.get('execution_id'):
                design = {'evidence_id': item['id'], **{key: proposal.get(key) for key in
                          ('research_question', 'success_criteria', 'failure_criteria')}}
                if node.get('iteration') is not None and not item.get('observations', {}).get('hypothesis_id'):
                    design['iteration'] = node['iteration']
                criteria.append(design)
        evidence.append(item)
    return {'brief': records.session().get('brief'), 'evidence': evidence, 'hypotheses': hypotheses,
            'measurement_criteria': criteria}
