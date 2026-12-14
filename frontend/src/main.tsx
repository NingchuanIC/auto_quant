import React from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import ResearchWorkbench from './ResearchWorkbench';

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ResearchWorkbench />
  </React.StrictMode>,
);
