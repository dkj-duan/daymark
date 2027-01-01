import React from 'react';

function S({ w, h, r = 6, style }) {
  return <span className="hm-skl-bar" style={{ width: w, height: h, borderRadius: r, ...style }} />;
}

function HeadBar({ titleW = 76 }) {
  return (
    <div className="hm-panel-head">
      <span className="hm-skl-inline"><S w={16} h={16} r={5} /><S w={titleW} h={13} /></span>
      <S w={44} h={20} r={8} />
    </div>
  );
}

function ListLines({ count = 3, icon = true }) {
  return (
    <div className="hm-skl-lines">
      {Array.from({ length: count }, (_, i) => (
        <div className="hm-skl-row-line" key={i}>
          {icon && <S w={16} h={16} r={5} />}
          <div className="hm-skl-col-bars">
            <S w={`${74 - (i % 3) * 12}%`} h={12} />
            <S w={`${46 + (i % 2) * 14}%`} h={10} />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function HomeSkeleton() {
  return (
    <div className="home-v5 home-v6 hm-skel" aria-hidden="true">
      <header className="hm-skl-head">
        <S w={200} h={54} r={14} />
        <div className="hm-skl-col-bars">
          <S w={168} h={22} r={8} />
          <S w={264} h={12} r={6} />
        </div>
        <div className="hm-skl-acts">
          {[54, 64, 64, 84].map((w, i) => <S key={i} w={w} h={32} r={10} />)}
        </div>
      </header>

      <div className="hm-capture">
        <S w={190} h={34} r={10} />
        <S w="56%" h={18} />
        <S w={96} h={14} />
        <S w={68} h={32} r={10} />
      </div>

      <div className="hm6-body">
        <div className="hm6-col-action">
          <div className="hm6-action-split">
            <section className="hm-panel hm-todo hm-skl-card">
              <HeadBar titleW={72} />
              <ListLines count={3} />
            </section>
            <section className="hm-panel hm-inbox hm-skl-card">
              <HeadBar titleW={80} />
              <ListLines count={3} icon={false} />
            </section>
          </div>
          <section className="hm-panel hm-feed hm-skl-card">
            <div className="hm-panel-head">
              <span className="hm-skl-inline"><S w={16} h={16} r={5} /><S w={68} h={13} /></span>
              <span className="hm-skl-acts"><S w={52} h={22} r={999} /><S w={52} h={22} r={999} /><S w={52} h={22} r={999} /></span>
            </div>
            <ListLines count={5} icon={false} />
          </section>
        </div>

        <aside className="hm6-col-context">
          <section className="hm-panel hm-pulse hm-skl-card">
            <HeadBar titleW={76} />
            <div className="hm6-pulse-list">
              {[0, 1].map((i) => (
                <div className="hm6-pulse-row" key={i}>
                  <S w={28} h={28} r={8} />
                  <div className="hm-skl-col-bars">
                    <S w={64} h={12} />
                    <S w={92} h={10} />
                  </div>
                  <S w={24} h={13} />
                </div>
              ))}
              <div className="hm6-pulse-ssh">
                <div className="hm6-pulse-row">
                  <S w={28} h={28} r={8} />
                  <div className="hm-skl-col-bars">
                    <S w={72} h={12} />
                    <S w={110} h={10} />
                  </div>
                  <S w={16} h={13} />
                </div>
              </div>
            </div>
            <div className="hm6-tools">
              {[0, 1, 2, 3, 4].map((i) => (
                <div className="hm-tool" key={i}>
                  <span className="anticon"><S w={14} h={14} r={4} /></span>
                  <S w={28} h={10} />
                </div>
              ))}
            </div>
          </section>

          <section className="hm-panel hm-track hm-skl-card">
            <div className="hm-panel-head">
              <span className="hm-skl-inline"><S w={64} h={13} /><S w={96} h={11} /></span>
              <S w={48} h={20} />
            </div>
            <div className="hm-skl-chart hm-chart">
              {[52, 38, 64, 44, 70, 28, 20].map((h, i) => <S key={i} w={14} h={`${h}%`} r={4} />)}
            </div>
            <div className="hm-skl-chart-foot"><S w={180} h={12} /></div>
          </section>

          <section className="hm-panel hm-timescale hm-skl-card">
            <div className="hm-panel-head">
              <span className="hm-skl-inline"><S w={16} h={16} r={5} /><S w={64} h={13} /></span>
              <S w={40} h={20} />
            </div>
            <div className="hm-skl-kv">
              <div className="hm-skl-kv-row"><S w={90} h={12} /><S w={44} h={13} /></div>
              <div className="hm-skl-kv-row"><S w={110} h={12} /><S w={38} h={13} /></div>
            </div>
            <S w="100%" h={30} r={10} />
          </section>
        </aside>
      </div>
    </div>
  );
}
