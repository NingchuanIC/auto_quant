import React from 'react';
import {createRoot} from 'react-dom/client';
import ResearchWorkbench from './ResearchWorkbench';
import './style.css';
createRoot(document.getElementById('root')!).render(<React.StrictMode><ResearchWorkbench /></React.StrictMode>);
