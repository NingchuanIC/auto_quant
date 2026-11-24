import {type ResultProps, resultContext} from '../result';
import {useEffect, useState} from 'react';
import type {Event} from '../../api';
import {Experiment} from '../../Experiment';
import {researchApi} from '../../researchApi';

export default function Result(props: ResultProps) {
  const {state, stage, execution, onStop} = props;
  const {session} = state;
  const {run, iteration} = resultContext(props);
  const [events, setEvents] = useState<Event[]>([]);
  const [logError, setLogError] = useState('');
  useEffect(() => {
    let current = true;
    researchApi.logs(session.id, execution.id).then(items => {
      if (!current) return;
      setLogError('');
      setEvents(items.map(item => ({
        sequence: item.sequence, timestamp: item.timestamp, module_name: stage, severity: 'INFO',
        event_type: String(item.payload.source ?? (item.type === 'execution.started' ? 'MODULE_STARTED' : item.type)),
        message: String(item.payload.message ?? ''), payload: {...item.payload, iteration},
      })));
    }).catch(err => { if (current) setLogError(err.message); });
    return () => { current = false; };
  }, [stage, state.cursor, session.id, execution.id, iteration]);

  return <>{logError && <p role="alert">{logError}</p>}<Experiment run={run} events={events} onStop={onStop} /></>;
}
