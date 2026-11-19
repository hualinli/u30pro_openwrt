# SPDX-License-Identifier: MIT
import asyncio
import re
import secrets

from dbus_next import Message, MessageType, Variant, DBusError
from dbus_next.aio import MessageBus
from dbus_next.constants import BusType
from dbus_next.service import ServiceInterface, method

from core import Invalid, address, boolean, plain, text

BLUEZ = 'org.bluez'
ADAPTER = BLUEZ + '.Adapter1'
DEVICE = BLUEZ + '.Device1'
PROPS = 'org.freedesktop.DBus.Properties'
MANAGER = 'org.freedesktop.DBus.ObjectManager'
AGENT = '/org/openwrt/F50ProBluetoothAgent'


class BluezError(Invalid):
    def __init__(self, name, message=''):
        self.name = name
        super().__init__(name + ': ' + message)


class PairAgent(ServiceInterface):
    def __init__(self, owner):
        super().__init__(BLUEZ + '.Agent1')
        self.owner = owner

    @method()
    def Release(self):
        self.owner.cancel_pairing()

    @method()
    def Cancel(self):
        self.owner.cancel_pairing()

    @method()
    async def RequestPinCode(self, device: 'o') -> 's':
        return await self.owner.prompt(device, 'pin')

    @method()
    async def RequestPasskey(self, device: 'o') -> 'u':
        return await self.owner.prompt(device, 'passkey')

    @method()
    def DisplayPinCode(self, device: 'o', pincode: 's'):
        self.owner.display(device, 'display_pin', pincode)

    @method()
    def DisplayPasskey(self, device: 'o', passkey: 'u', entered: 'q'):
        self.owner.display(device, 'display_passkey', f'{passkey:06d}', entered)

    @method()
    async def RequestConfirmation(self, device: 'o', passkey: 'u'):
        await self.owner.prompt(device, 'confirm', f'{passkey:06d}')

    @method()
    async def RequestAuthorization(self, device: 'o'):
        await self.owner.prompt(device, 'authorize')

    @method()
    async def AuthorizeService(self, device: 'o', service: 's'):
        await self.owner.prompt(device, 'service', service)


class Bluez:
    def __init__(self):
        self.bus = None
        self.objects = {}
        self.pending = {}
        self.pairing_device = None
        self.discovery = set()
        self.adapter = ''
        self.agent_registered = False
        self.refresh_lock = asyncio.Lock()
        self.scan_generation = 0
        self.state_changed = asyncio.Event()

    def changed(self):
        previous = self.state_changed
        self.state_changed = asyncio.Event()
        previous.set()

    async def call(self, path, interface, member, signature='', body=None):
        if self.bus is None:
            raise Invalid('bluetooth_bus_unavailable')
        reply = await asyncio.wait_for(self.bus.call(Message(
            destination=BLUEZ, path=path, interface=interface, member=member,
            signature=signature, body=body or [])), 100 if member == 'Pair' else 15)
        if reply.message_type == MessageType.ERROR:
            raise BluezError(reply.error_name, str(reply.body[0]) if reply.body else '')
        return reply.body

    async def start(self):
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self.bus.add_message_handler(self.signal)
        for rule in (
            "type='signal',sender='org.bluez'",
            "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='org.bluez'",
        ):
            response = await asyncio.wait_for(self.bus.call(Message(destination='org.freedesktop.DBus',
                path='/org/freedesktop/DBus', interface='org.freedesktop.DBus',
                member='AddMatch', signature='s', body=[rule])), 5)
            if response.message_type == MessageType.ERROR:
                raise Invalid('bluetooth_signal_subscription_failed')
        self.bus.export(AGENT, PairAgent(self))
        try:
            await self.refresh()
        except Invalid:
            # BlueZ can still be starting. Enabling Bluetooth rechecks the bus.
            pass

    async def refresh(self):
        async with self.refresh_lock:
            self.objects = plain((await self.call('/', MANAGER, 'GetManagedObjects'))[0])
            if not self.agent_registered:
                await self.call('/org/bluez', BLUEZ + '.AgentManager1', 'RegisterAgent',
                                'os', [AGENT, 'KeyboardDisplay'])
                self.agent_registered = True
        self.changed()

    def signal(self, message):
        if message.message_type != MessageType.SIGNAL:
            return
        if (message.interface == 'org.freedesktop.DBus' and message.member == 'NameOwnerChanged'
                and message.body[0] == BLUEZ):
            self.objects.clear()
            self.agent_registered = False
            self.discovery.clear()
            self.cancel_pairing()
            if message.body[2]:
                asyncio.create_task(self._refresh_after_restart())
        elif message.interface == MANAGER and message.member == 'InterfacesAdded':
            path, interfaces = message.body
            self.objects.setdefault(path, {}).update(plain(interfaces))
        elif message.interface == MANAGER and message.member == 'InterfacesRemoved':
            path, interfaces = message.body
            for interface in interfaces:
                self.objects.get(path, {}).pop(interface, None)
            if not self.objects.get(path):
                self.objects.pop(path, None)
            if ADAPTER in interfaces:
                self.discovery.discard(path)
        elif message.interface == PROPS and message.member == 'PropertiesChanged':
            interface, changed, invalidated = message.body
            props = self.objects.setdefault(message.path, {}).setdefault(interface, {})
            props.update(plain(changed))
            for key in invalidated:
                props.pop(key, None)
            if interface == ADAPTER and props.get('Powered') is False:
                self.discovery.discard(message.path)
        self.changed()

    async def _refresh_after_restart(self):
        try:
            await self.refresh()
        except (Invalid, OSError, asyncio.TimeoutError):
            pass

    def snapshot(self):
        path = '/org/bluez/' + self.adapter
        adapter = self.objects.get(path, {}).get(ADAPTER, {})
        fields = ('Address', 'Alias', 'Name', 'RSSI', 'Paired', 'Connected')
        devices = [{key: props[key] for key in fields if key in props}
                   for p, interfaces in self.objects.items()
                   if self.in_scope(p) and (props := interfaces.get(DEVICE)) and 'Address' in props]
        devices.sort(key=lambda d: (not d.get('Connected', False), not d.get('Paired', False),
                                    -d.get('RSSI', -127), d['Address']))
        return {'powered': bool(adapter.get('Powered')), 'scanning': path in self.discovery,
                'devices': devices[:80],
                'pairing': [dict(id=key, **item['display']) for key, item in self.pending.items()]}

    def in_scope(self, path):
        return bool(self.adapter and path.startswith('/org/bluez/' + self.adapter + '/'))

    def select(self, name):
        if not re.fullmatch(r'hci[0-9]{1,3}', name):
            raise Invalid('invalid_adapter')
        self.adapter = name

    def adapter_path(self):
        path = '/org/bluez/' + self.adapter
        if not self.adapter or ADAPTER not in self.objects.get(path, {}):
            raise Invalid('no_bluetooth_adapter')
        return path

    def device_path(self, mac):
        mac = address(mac)
        path = self.adapter_path() + '/dev_' + mac.replace(':', '_')
        if DEVICE not in self.objects.get(path, {}):
            raise Invalid('device_not_found_scan_first')
        return path

    async def set_property(self, path, interface, key, signature, value):
        await self.call(path, PROPS, 'Set', 'ssv', [interface, key, Variant(signature, value)])

    async def power(self, enabled, timeout=10):
        enabled = boolean(enabled)
        path = self.adapter_path()
        if self.objects[path][ADAPTER].get('Powered') == enabled:
            return
        try:
            await self.set_property(path, ADAPTER, 'Powered', 'b', enabled)
        except BluezError as error:
            # Releasing HCI rfkill may already have started this same transition.
            # Busy alone is not success: require the actual Powered signal below.
            if error.name not in (BLUEZ + '.Error.Busy', BLUEZ + '.Error.InProgress'):
                raise
        deadline = asyncio.get_running_loop().time() + timeout
        while self.objects.get(path, {}).get(ADAPTER, {}).get('Powered') != enabled:
            if ADAPTER not in self.objects.get(path, {}):
                raise Invalid('bluetooth_adapter_removed')
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise Invalid('bluetooth_power_transition_timed_out')
            try:
                await asyncio.wait_for(self.state_changed.wait(), remaining)
            except asyncio.TimeoutError:
                raise Invalid('bluetooth_power_transition_timed_out')

    async def scan(self, transport, seconds=30):
        if transport not in ('le', 'bredr', 'auto'):
            raise Invalid('invalid_transport')
        path = self.adapter_path()
        # Stop only the session owned by this D-Bus connection, never another app's scan.
        await self.stop_scan()
        await self.call(path, ADAPTER, 'SetDiscoveryFilter', 'a{sv}',
                        [{'Transport': Variant('s', transport), 'DuplicateData': Variant('b', False)}])
        await self.call(path, ADAPTER, 'StartDiscovery')
        self.discovery.add(path)
        if seconds:
            asyncio.create_task(self._stop_scan_later(path, seconds, self.scan_generation))

    async def _stop_scan_later(self, path, seconds, generation):
        await asyncio.sleep(seconds)
        if path in self.discovery and generation == self.scan_generation:
            try:
                await self.stop_scan()
            except (Invalid, OSError, asyncio.TimeoutError):
                pass

    async def stop_scan(self):
        self.scan_generation += 1
        for path in list(self.discovery):
            try:
                await self.call(path, ADAPTER, 'StopDiscovery')
            finally:
                self.discovery.discard(path)

    async def device_action(self, mac, action):
        path = self.device_path(mac)
        if action == 'pair':
            self.pairing_device = path
            try:
                await self.call(path, DEVICE, 'Pair')
            finally:
                self.pairing_device = None
                self.cancel_pairing()
        elif action in ('connect', 'disconnect'):
            await self.call(path, DEVICE, 'Connect' if action == 'connect' else 'Disconnect')
        elif action == 'forget':
            await self.call(self.adapter_path(), ADAPTER, 'RemoveDevice', 'o', [path])
        else:
            raise Invalid('invalid_device_action')

    def display(self, path, kind, value, entered=0):
        if path != self.pairing_device:
            return
        for key, pending in list(self.pending.items()):
            if pending['future'] is None:
                self.pending.pop(key)
        token = secrets.token_hex(12)
        self.pending[token] = {'display': {'device': path.rsplit('/', 1)[-1].replace('dev_', '').replace('_', ':'),
                                'kind': kind, 'value': value, 'entered': entered}, 'future': None}

    async def prompt(self, path, kind, value=''):
        if path != self.pairing_device:
            raise DBusError(BLUEZ + '.Error.Rejected', 'Adapter not selected')
        token = secrets.token_hex(12)
        future = asyncio.get_running_loop().create_future()
        self.pending[token] = {'display': {'device': path.rsplit('/', 1)[-1].replace('dev_', '').replace('_', ':'),
                                         'kind': kind, 'value': value}, 'future': future}
        try:
            return await asyncio.wait_for(future, 80)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            raise DBusError(BLUEZ + '.Error.Canceled', 'Pairing canceled') from error
        finally:
            self.pending.pop(token, None)

    def reply(self, token, accept, value=''):
        boolean(accept)
        request = self.pending.get(text(token, 32))
        if not request or request['future'] is None or request['future'].done():
            raise Invalid('pairing_request_expired')
        future, kind = request['future'], request['display']['kind']
        if not accept:
            future.set_exception(DBusError(BLUEZ + '.Error.Rejected', 'Rejected by user'))
        elif kind == 'pin':
            value = text(value, 16)
            if not value:
                raise Invalid('pin_required')
            future.set_result(value)
        elif kind == 'passkey':
            if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,6}', value):
                raise Invalid('invalid_passkey')
            future.set_result(int(value))
        else:
            future.set_result(None)
        return {}

    def cancel_pairing(self):
        for request in self.pending.values():
            future = request['future']
            if future and not future.done():
                future.cancel()
        self.pending.clear()
