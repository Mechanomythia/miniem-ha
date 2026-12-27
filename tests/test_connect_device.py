"""Configure → Connect a device, over the API the web page uses."""

from http import HTTPStatus

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

FLOW = "/api/config/config_entries/options/flow"


async def _client(hass, hass_client):
    entry = MockConfigEntry(domain="miniem", data={})
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "config", {})
    assert await async_setup_component(hass, "miniem", {})
    await hass.async_block_till_done()
    return entry, await hass_client()


async def _post(client, path, body):
    response = await client.post(path, json=body)
    assert response.status == HTTPStatus.OK, await response.text()
    return await response.json()


async def test_code_holds_address_and_working_token(hass, hass_client, hass_client_no_auth, hass_admin_user):
    await hass.config.async_update(external_url="https://home.example.org")
    entry, client = await _client(hass, hass_client)
    form = await _post(client, FLOW, {"handler": entry.entry_id})
    assert [field["default"] for field in form["data_schema"]] == ["https://home.example.org", "Rabbit R1"]

    answer = {"address": "https://Home.example.org:8443/lovelace/0", "name": "Rabbit R1"}
    shown = await _post(client, f"{FLOW}/{form['flow_id']}", answer)
    assert shown["step_id"] == "scan"
    address, token = shown["data_schema"][0]["selector"]["qr_code"]["data"].split(" ")
    assert address == "https://home.example.org:8443"
    assert "token" not in str(shown["description_placeholders"])

    device = await hass_client_no_auth()
    headers = {"Authorization": f"Bearer {token}"}
    response = await device.get("/api/miniem/cards?device_id=x", headers=headers)
    assert (response.status, await response.json()) == (HTTPStatus.OK, {"cards": []})
    made = [token for token in hass_admin_user.refresh_tokens.values() if token.client_name == "Rabbit R1"]
    assert len(made) == 1

    done = await _post(client, f"{FLOW}/{form['flow_id']}", {})
    assert done["type"] == "create_entry"
    assert token not in str(entry.as_dict()), "the token is not kept with the entry"

    # The same name again makes no second token.
    form = await _post(client, FLOW, {"handler": entry.entry_id})
    again = await _post(client, f"{FLOW}/{form['flow_id']}", answer)
    assert again["errors"] == {"name": "name_taken"}
    hass.auth.async_remove_refresh_token(made[0])
    response = await device.get("/api/miniem/cards?device_id=x", headers=headers)
    assert response.status == HTTPStatus.UNAUTHORIZED, "deleting the token cuts the device off"


async def test_wrong_input_makes_no_token(hass, hass_client, hass_admin_user):
    entry, client = await _client(hass, hass_client)
    form = await _post(client, FLOW, {"handler": entry.entry_id})
    assert form["data_schema"][0]["default"] == ""
    before = len(hass_admin_user.refresh_tokens)
    for address in ("http://home.example.org", "", "https://", "https://a b", "https://x:port"):
        shown = await _post(client, f"{FLOW}/{form['flow_id']}", {"address": address, "name": "R1"})
        assert shown["errors"] == {"address": "bad_address"}, address
    shown = await _post(client, f"{FLOW}/{form['flow_id']}", {"address": "home.example.org", "name": " "})
    assert shown["errors"] == {"name": "no_name"}
    assert len(hass_admin_user.refresh_tokens) == before


async def test_only_admins(hass, hass_client, hass_admin_user):
    entry, client = await _client(hass, hass_client)
    hass_admin_user.groups = []
    response = await client.post(FLOW, json={"handler": entry.entry_id})
    assert response.status == HTTPStatus.UNAUTHORIZED
