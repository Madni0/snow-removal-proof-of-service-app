// Snow removal proof of service - driver app (React Native / Expo).
// Check in with GPS, before/after photos, plow/shovel/salt log, complete = record locked.
// Demo uses fictional sites and data. Messages to property managers are simulated by the backend.
import { useEffect, useState, useCallback } from 'react';
import { Image, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import * as Location from 'expo-location';
import * as ImagePicker from 'expo-image-picker';

const API = Platform.OS === 'web' ? '' : (process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8000');
const DRIVER = 'Sam K. (fictional)';
const SERVICES = ['Plowed lot', 'Shovelled walks', 'Salted lot', 'Salted walks'];
const CONDITIONS = ['Snowing', 'Freezing rain', 'Icy', 'Clear'];

async function api(path, opts = {}) {
  const r = await fetch(API + path, opts);
  const body = await r.json();
  if (!r.ok) throw new Error(body.detail || 'Request failed');
  return body;
}

export default function App() {
  const [sites, setSites] = useState([]);
  const [site, setSite] = useState(null);
  const [visit, setVisit] = useState(null);
  const [done, setDone] = useState(null);

  const load = useCallback(() => api('/api/sites').then(setSites).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);

  const back = () => { setSite(null); setVisit(null); setDone(null); load(); };

  return (
    <View style={s.root}>
      <StatusBar style="light" />
      <View style={s.top}>
        <Text style={s.topTitle}>{site ? site.name : "Tonight's route"}</Text>
        <Text style={s.topSub}>{site ? site.address : `${DRIVER} · ${sites.filter(x => x.done_today).length}/${sites.length} cleared`}</Text>
      </View>
      {!site && <RouteList sites={sites} onPick={setSite} />}
      {site && !done && <VisitScreen site={site} visit={visit} setVisit={setVisit} onDone={setDone} />}
      {done && <DoneScreen v={done} onNext={back} />}
    </View>
  );
}

function RouteList({ sites, onPick }) {
  return (
    <ScrollView contentContainerStyle={s.pad}>
      {sites.map((x, i) => (
        <Pressable key={x.id} testID={`site-${x.id}`} onPress={() => onPick(x)} style={s.siteRow}>
          <Text style={s.num}>{i + 1}</Text>
          <View style={{ flex: 1 }}>
            <Text style={s.siteName}>{x.name}</Text>
            <Text style={s.mut}>{x.address}</Text>
          </View>
          <Text style={[s.pill, x.done_today ? s.pillDone : s.pillDue]}>
            {x.done_today ? `Cleared ${x.last_completed_local}` : 'Due'}
          </Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}

function VisitScreen({ site, visit, setVisit, onDone }) {
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const [services, setServices] = useState(['Plowed lot']);
  const [salt, setSalt] = useState('0');
  const [cond, setCond] = useState('Snowing');
  const [temp, setTemp] = useState('');

  const checkIn = async () => {
    setErr(''); setBusy('gps');
    try {
      const perm = await Location.requestForegroundPermissionsAsync();
      if (perm.status !== 'granted') throw new Error('Location permission is needed to check in');
      const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High });
      const v = await api('/api/visits/checkin', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ site_id: site.id, driver: DRIVER, lat: pos.coords.latitude, lng: pos.coords.longitude }),
      });
      setVisit(v);
    } catch (e) { setErr(e.message); }
    setBusy('');
  };

  const photo = async (kind) => {
    setErr('');
    const pick = Platform.OS === 'web' ? ImagePicker.launchImageLibraryAsync : ImagePicker.launchCameraAsync;
    if (Platform.OS !== 'web') {
      const p = await ImagePicker.requestCameraPermissionsAsync();
      if (!p.granted) { setErr('Camera permission is needed'); return; }
    }
    const res = await pick({ mediaTypes: ['images'], quality: 0.7, exif: false });
    if (res.canceled) return;
    const a = res.assets[0];
    setBusy(kind);
    try {
      const fd = new FormData();
      if (Platform.OS === 'web') fd.append('file', a.file || (await (await fetch(a.uri)).blob()), `${kind}.jpg`);
      else fd.append('file', { uri: a.uri, name: `${kind}.jpg`, type: a.mimeType || 'image/jpeg' });
      setVisit(await api(`/api/visits/${visit.id}/photo/${kind}`, { method: 'POST', body: fd }));
    } catch (e) { setErr(e.message); }
    setBusy('');
  };

  const toggle = (x) => setServices(services.includes(x) ? services.filter(y => y !== x) : [...services, x]);
  const salting = services.some(x => x.startsWith('Salted'));

  const complete = async () => {
    setErr(''); setBusy('done');
    try {
      const v = await api(`/api/visits/${visit.id}/complete`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ services, salt_lb: Number(salt) || 0, conditions: cond, temp_f: temp === '' ? null : Number(temp) }),
      });
      onDone(v);
    } catch (e) { setErr(e.message); }
    setBusy('');
  };

  if (!visit) {
    return (
      <View style={s.pad}>
        <Text style={s.step}>Step 1 · Check in</Text>
        <Text style={s.mut}>Your GPS position is checked against the site. Times come from the server, not the phone.</Text>
        <Pressable testID="checkin" onPress={checkIn} style={[s.btn, { marginTop: 18 }]}>
          <Text style={s.btnText}>{busy ? 'Getting GPS…' : 'Check in at site'}</Text>
        </Pressable>
        {!!err && <Text style={s.err}>{err}</Text>}
      </View>
    );
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <View testID="gps" style={[s.banner, visit.on_site ? s.bannerOk : s.bannerBad]}>
        <Text style={[s.bannerText, { color: visit.on_site ? '#166534' : '#991b1b' }]}>
          {visit.on_site ? '✓ On site' : '⚠ Off site'} · {Math.round(visit.distance_m)} m from lot · {visit.checkin_at_local}
        </Text>
      </View>

      <Text style={s.step}>Step 2 · Photos</Text>
      <View style={s.photos}>
        {['before', 'after'].map(kind => (
          <Pressable key={kind} testID={`photo-${kind}`} onPress={() => photo(kind)} style={s.photoBox}>
            {visit[`${kind}_url`]
              ? <Image source={{ uri: API + visit[`${kind}_url`] }} style={s.photoImg} />
              : <Text style={s.photoPh}>{busy === kind ? 'Uploading…' : `+ ${kind === 'before' ? 'Before' : 'After'} photo`}</Text>}
            {!!visit[`${kind}_at_local`] && <Text style={s.photoTag}>{kind === 'before' ? 'Before' : 'After'} {visit[`${kind}_at_local`]}</Text>}
          </Pressable>
        ))}
      </View>

      <Text style={s.step}>Step 3 · Work done</Text>
      <View style={s.chips}>
        {SERVICES.map(x => (
          <Pressable key={x} testID={`svc-${x}`} onPress={() => toggle(x)} style={[s.chip, services.includes(x) && s.chipOn]}>
            <Text style={[s.chipText, services.includes(x) && s.chipTextOn]}>{x}</Text>
          </Pressable>
        ))}
      </View>
      {salting && (
        <View style={s.saltRow}>
          <Text style={s.label}>Salt used</Text>
          <Pressable testID="salt-minus" onPress={() => setSalt(String(Math.max(0, (Number(salt) || 0) - 50)))} style={s.step50}><Text style={s.step50t}>−50</Text></Pressable>
          <TextInput testID="salt" value={salt} onChangeText={setSalt} keyboardType="numeric" style={s.input} />
          <Text style={s.mut}>lb</Text>
          <Pressable testID="salt-plus" onPress={() => setSalt(String((Number(salt) || 0) + 50))} style={s.step50}><Text style={s.step50t}>+50</Text></Pressable>
        </View>
      )}
      <View style={[s.chips, { marginTop: 8 }]}>
        {CONDITIONS.map(x => (
          <Pressable key={x} testID={`cond-${x}`} onPress={() => setCond(x)} style={[s.chipSm, cond === x && s.chipOn]}>
            <Text style={[s.chipText, cond === x && s.chipTextOn]}>{x}</Text>
          </Pressable>
        ))}
        <TextInput testID="temp" value={temp} onChangeText={setTemp} placeholder="°F" keyboardType="numeric" style={[s.input, { width: 64 }]} />
      </View>

      <Pressable testID="complete" disabled={!visit.after_url || busy === 'done'} onPress={complete}
        style={[s.btn, { marginTop: 16 }, !visit.after_url && s.btnOff]}>
        <Text style={s.btnText}>{visit.after_url ? 'Complete & lock record' : 'Add the after photo first'}</Text>
      </Pressable>
      {!!err && <Text style={s.err}>{err}</Text>}
    </ScrollView>
  );
}

function DoneScreen({ v, onNext }) {
  return (
    <View style={[s.pad, { alignItems: 'center' }]} testID="done">
      <View style={s.bigCheck}><Text style={{ color: '#fff', fontSize: 44, fontWeight: '800' }}>✓</Text></View>
      <Text style={s.doneTitle}>Visit locked</Text>
      <Text style={s.mut}>{v.site_name} · {v.checkin_at_local}–{v.completed_at_local}</Text>
      <View style={s.doneCard}>
        <Text style={s.doneLine}>{v.services.join(' · ')}{v.salt_lb ? ` · ${Math.round(v.salt_lb)} lb salt` : ''}</Text>
        <Text style={s.doneLine}>Before + after photos · GPS {Math.round(v.distance_m)} m</Text>
        <Text style={s.doneLine}>Record ref {v.hash.slice(0, 8)} (can't be edited later)</Text>
      </View>
      <Text style={[s.mut, { marginTop: 10, textAlign: 'center' }]}>Property manager notified ({v.message.channel})</Text>
      <Pressable testID="next" onPress={onNext} style={[s.btn, { marginTop: 18, alignSelf: 'stretch' }]}>
        <Text style={s.btnText}>Next site</Text>
      </Pressable>
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#f1f5f9' },
  top: { backgroundColor: '#0f172a', paddingTop: 22, paddingBottom: 14, paddingHorizontal: 18 },
  topTitle: { color: '#fff', fontSize: 20, fontWeight: '800' },
  topSub: { color: '#94a3b8', fontSize: 13, marginTop: 2 },
  pad: { padding: 16 },
  siteRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 12, padding: 12, marginBottom: 8, borderWidth: 1, borderColor: '#e2e8f0' },
  num: { width: 26, height: 26, borderRadius: 13, backgroundColor: '#e2e8f0', textAlign: 'center', lineHeight: 26, fontWeight: '700', marginRight: 10, color: '#334155' },
  siteName: { fontSize: 15, fontWeight: '700', color: '#0f172a' },
  mut: { color: '#64748b', fontSize: 13 },
  pill: { fontSize: 12, fontWeight: '700', paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999, overflow: 'hidden' },
  pillDone: { backgroundColor: '#dcfce7', color: '#15803d' },
  pillDue: { backgroundColor: '#fef3c7', color: '#b45309' },
  step: { fontSize: 13, fontWeight: '800', color: '#334155', textTransform: 'uppercase', letterSpacing: 0.5, marginTop: 14, marginBottom: 8 },
  btn: { backgroundColor: '#1d4ed8', borderRadius: 12, paddingVertical: 15, alignItems: 'center' },
  btnOff: { backgroundColor: '#94a3b8' },
  btnText: { color: '#fff', fontWeight: '800', fontSize: 16 },
  err: { color: '#b91c1c', marginTop: 10, fontWeight: '600' },
  banner: { borderRadius: 10, padding: 10, borderWidth: 1 },
  bannerOk: { backgroundColor: '#dcfce7', borderColor: '#86efac' },
  bannerBad: { backgroundColor: '#fee2e2', borderColor: '#fca5a5' },
  bannerText: { fontWeight: '700', fontSize: 14 },
  photos: { flexDirection: 'row', gap: 10 },
  photoBox: { flex: 1, aspectRatio: 4 / 3, backgroundColor: '#fff', borderRadius: 10, borderWidth: 2, borderStyle: 'dashed', borderColor: '#94a3b8', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' },
  photoImg: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  photoPh: { color: '#1d4ed8', fontWeight: '700' },
  photoTag: { position: 'absolute', left: 6, bottom: 6, backgroundColor: 'rgba(15,23,42,0.8)', color: '#fff', fontSize: 11, fontWeight: '700', paddingHorizontal: 6, paddingVertical: 2, borderRadius: 5 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' },
  chip: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 999, backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1' },
  chipSm: { paddingHorizontal: 10, paddingVertical: 7, borderRadius: 999, backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1' },
  chipOn: { backgroundColor: '#1d4ed8', borderColor: '#1d4ed8' },
  chipText: { fontWeight: '600', color: '#334155', fontSize: 13 },
  chipTextOn: { color: '#fff' },
  saltRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 10 },
  label: { fontWeight: '700', color: '#334155', marginRight: 2 },
  input: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 7, width: 74, fontSize: 15, outlineStyle: 'none' },
  step50: { backgroundColor: '#e2e8f0', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 8 },
  step50t: { fontWeight: '800', color: '#334155' },
  bigCheck: { width: 84, height: 84, borderRadius: 42, backgroundColor: '#16a34a', alignItems: 'center', justifyContent: 'center', marginTop: 24 },
  doneTitle: { fontSize: 24, fontWeight: '800', color: '#0f172a', marginTop: 12 },
  doneCard: { backgroundColor: '#fff', borderRadius: 12, padding: 14, marginTop: 16, alignSelf: 'stretch', borderWidth: 1, borderColor: '#e2e8f0', gap: 6 },
  doneLine: { fontSize: 14, color: '#0f172a', fontWeight: '600' },
});
