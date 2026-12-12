// Called by the existing, serialized call-event consumer. No modem commands.
const LIVE = ['dialing', 'ringing-out', 'ringing-in', 'waiting', 'active', 'held'];
return function(state, event, stamp) {
    if (type(event) != 'object' || event.observer_ready !== true)
        return state; // A lost observer is not a hangup or a missed call.
    if (type(event.calls) != 'array' || length(event.calls) > 32)
        die('Invalid call snapshot\n');
    state ??= { version: 1, boot: stamp.boot, session: event.observer_session ?? '',
                sequence: 0, active: {}, records: [] };
    if (state.version != 1 || type(state.active) != 'object' || type(state.records) != 'array')
        die('Invalid call history file\n');
    function finish(call, interrupted) {
        unshift(state.records, {
            id: call.id, number: call.number, card: call.card,
            direction: call.direction, started: call.started,
            ended: interrupted ? null : stamp.wall,
            duration: interrupted ? null : call.connected == null ? 0 : max(0, int(stamp.mono - call.connected)),
            result: interrupted ? 'interrupted' : call.connected != null ? 'answered' :
                    call.direction == 'incoming' ? 'missed' :
                    call.direction == 'outgoing' ? 'outgoing' : 'unknown'
        });
    }
    let session = event.observer_session ?? '';
    if (state.boot != stamp.boot || state.session != session) {
        for (let key, call in state.active) finish(call, true);
        state.active = {};
        state.boot = stamp.boot;
        state.session = session;
    }
    let present = {};
    for (let c in event.calls) {
        if (type(c) != 'object') die('Invalid call snapshot entry\n');
        if (type(c.id) != 'string' || length(c.id) > 256 ||
            index(['incoming', 'outgoing', 'unknown'], c.direction) < 0)
            die('Invalid call identity\n');
        let key = 'call:' + c.id;
        present[key] = true;
        if (index(LIVE, c.state) < 0) continue; // An unresolved object is not a hangup.
        let call = state.active[key];
        if (call && call.direction != 'unknown' && c.direction != 'unknown' && call.direction != c.direction) {
            finish(call, true); call = null;
        }
        call ??= { id: stamp.boot + ':' + (++state.sequence),
            started: stamp.wall, connected: null, direction: c.direction };
        if (c.direction != 'unknown') call.direction = c.direction;
        if (c.number || call.number == null)
            call.number = substr('' + (c.number ?? ''), 0, 128);
        call.card = c.card === 0 || c.card === 1 ? c.card : call.card ?? null;
        if (call.connected == null && index(['active', 'held'], c.state) >= 0)
            call.connected = stamp.mono;
        state.active[key] = call;
    }
    for (let key, call in state.active) {
        if (present[key]) continue;
        finish(call, false);
        delete state.active[key];
    }
    state.records = slice(state.records, 0, 500);
    return state;
};
