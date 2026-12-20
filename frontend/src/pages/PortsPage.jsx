import React, { useState } from 'react';
import { Segmented } from 'antd';
import PortMonitor from '../features/ports/PortMonitor.jsx';
import ProcessView from '../features/ports/ProcessView.jsx';

export default function PortsPage({ initialQ = '', selectedPid = null }) {
  return <PortWorkspace key={initialQ + '/' + selectedPid} initialQ={initialQ} selectedPid={selectedPid} />;
}

function PortWorkspace({ initialQ, selectedPid }) {
  const [view, setView] = useState('ports');
  const [target, setTarget] = useState(null);
  const [port, setPort] = useState(null);
  const switcher = (
    <Segmented value={view} onChange={setView} options={[
      { value: 'ports', label: '端口列表' }, { value: 'tree', label: '进程树' },
    ]} />
  );
  return (
    <>
      <PortMonitor active={view === 'ports'} initialQ={initialQ} selectedPid={selectedPid}
        switcher={switcher} jump={port}
        openProcess={(pid) => { setTarget({ pid }); setView('tree'); }} />
      <ProcessView active={view === 'tree'} target={target} switcher={switcher}
        openPort={(number, pid) => { setPort({ number, pid }); setView('ports'); }} />
    </>
  );
}
