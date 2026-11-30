# SPDX-License-Identifier: GPL-3.0-or-later

from unittest.mock import Mock, patch

import pytest
from pyVmomi import vim

from ansible_collections.community.vmware.plugins.modules import vmware_vspan_session as vspan
from ...utils import AnsibleExitJson, exit_json


@pytest.fixture
def switch_session():
    module = Mock()
    module.exit_json.side_effect = exit_json
    module.params = dict.fromkeys((
        'source_port_transmitted', 'source_port_received', 'destination_port', 'encapsulation_vlan_id',
        'strip_original_vlan', 'mirrored_packet_length', 'source_vm_transmitted', 'source_vm_received',
    ))
    module.params.update(switch='dvs', name='Mirror - TEST ', state='present', enabled=False,
                         description='mirror', normal_traffic_allowed=True, sampling_rate=1,
                         session_type='remoteMirrorDest', destination_vm={'name': 'VM', 'nic_label': 'nic'})
    def connect(session, module):
        session.content = Mock()
        session.module = module

    with patch.object(vspan.PyVmomi, '__init__', connect), patch.object(vspan, 'find_dvs_by_name') as lookup:
        session = vspan.VMwareVspanSession(module)
        dvs = lookup.return_value
        port = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts(portKey=['15'])
        current = vim.dvs.VmwareDistributedVirtualSwitch.VspanSession(
            name=module.params['name'], key='42', sessionType='remoteMirrorDest', enabled=False,
            description='mirror', samplingRate=1, normalTrafficAllowed=True, destinationPort=port,
        )
        dvs.config.vspanSession = [current]
        session.get_vm_port = Mock(return_value='15')
        yield session, current


def test_reapply_same_session(switch_session):
    session, current = switch_session
    current.sourcePortReceived = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts()
    current.encapsulationVlanId = 0
    with pytest.raises(AnsibleExitJson) as result:
        session.process_operation()
    assert result.value.args[0]['changed'] is False
    session.get_vm_port.assert_called_once_with('VM', 'nic')
    session.dv_switch.ReconfigureDvs_Task.assert_not_called()
    session.dv_switch.ReconfigureDVPort_Task.assert_not_called()


@pytest.mark.parametrize('difference', ['port', 'enabled', 'description', 'vlan'])
def test_reconfigure_different_session(switch_session, difference):
    session, current = switch_session
    if difference == 'port':
        current.destinationPort.portKey = ['115']
    elif difference == 'vlan':
        current.sourcePortReceived = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts(vlans=[100])
    elif difference == 'enabled':
        current.enabled = True
    else:
        current.description = 'old description'
    session.remove_vspan_session = Mock()
    session.add_vspan_session = Mock(return_value={'changed': True})
    with pytest.raises(AnsibleExitJson) as result:
        session.process_operation()
    assert result.value.args[0]['changed']
    desired, = session.add_vspan_session.call_args.args
    assert desired.enabled is False
    assert desired.destinationPort.portKey == ['15']
    session.remove_vspan_session.assert_called_once()
    session.add_vspan_session.assert_called_once()


@pytest.mark.parametrize(('kind', 'selector', 'destination'), [
    ('dvPortMirror', 'portKey', '15'),
    ('remoteMirrorSource', 'uplinkPortName', 'uplink1'),
    ('encapsulatedRemoteMirrorSource', 'ipAddress', '192.0.2.7'),
])
def test_port_selectors_round_trip(switch_session, kind, selector, destination):
    session, current = switch_session
    session.session_type = current.sessionType = kind
    session.get_vm_port.return_value = destination
    current.destinationPort = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts(**{selector: [destination]})
    session.source_port_transmitted = session.source_port_received = '12'
    current.sourcePortTransmitted = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts(portKey=['12'])
    current.sourcePortReceived = vim.dvs.VmwareDistributedVirtualSwitch.VspanPorts(portKey=['12'])
    with pytest.raises(AnsibleExitJson) as result:
        session.process_operation()
    assert result.value.args[0]['changed'] is False
    session.dv_switch.ReconfigureDvs_Task.assert_not_called()


def test_create_reapply_and_remove(switch_session):
    session, _ = switch_session
    dvs = session.dv_switch
    dvs.config.vspanSession = []
    dvs.config.configVersion = '1'
    operations = []

    def reconfigure(spec):
        change, = spec.vspanConfigSpec
        operations.append(change.operation)
        if change.operation == 'add':
            change.vspanSession.key = '42'
            dvs.config.vspanSession.append(change.vspanSession)
        elif change.operation == 'remove':
            assert change.vspanSession.key == dvs.config.vspanSession[0].key
            dvs.config.vspanSession.pop()

    dvs.ReconfigureDvs_Task.side_effect = reconfigure
    with patch.object(vspan, 'wait_for_task'):
        for expected_change in (True, False):
            with pytest.raises(AnsibleExitJson) as result:
                session.process_operation()
            assert result.value.args[0]['changed'] is expected_change
        assert operations == ['add']
        assert dvs.config.vspanSession[0].enabled is False

        session.state = 'absent'
        with pytest.raises(AnsibleExitJson) as result:
            session.process_operation()
        assert result.value.args[0]['changed']
        assert operations == ['add', 'remove']
